"""DataUpdateCoordinator für Fronius Modbus TCP."""

from __future__ import annotations

import logging
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import sunspec
from .api import (
    EXC_GATEWAY_PATH,
    EXC_GATEWAY_TARGET,
    FroniusConnectionError,
    FroniusData,
    FroniusModbusClient,
    FroniusModbusError,
    InverterInfo,
    MeterInfo,
)
from .const import (
    CONF_ALLOW_CONTROL,
    CONF_METER_SEARCH,
    CONF_METER_UNIT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SITE_REGISTERS,
    DEFAULT_REVERT_SECONDS,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    METER_RETRY_INTERVAL,
    METER_SEARCH_INTERVAL,
    METER_UNIT_ID_DATAMANAGER,
    METER_UNIT_ID_GEN24,
    MIN_REVERT_SECONDS,
    OFFLINE_FAILURE_THRESHOLD,
    OFFLINE_SCAN_INTERVAL,
    OFFLINE_SCAN_INTERVAL_ALWAYS_ON,
    REVERT_INTERVAL_FACTOR,
)

_LOGGER = logging.getLogger(__name__)


class DeviceUnreachable(UpdateFailed):
    """Gerät antwortet nicht (aus, Nachtabschaltung, Netzwerk) – kein Defekt."""


def _is_unreachable(err: FroniusModbusError) -> bool:
    """Keine Antwort: Verbindung/Timeout oder Gateway meldet "Ziel antwortet nicht".

    Antwortet das Gerät dagegen mit einem anderen Fehler (z. B. unzulässige
    Adresse), ist das ein echter Fehler und bleibt einer.
    """
    return isinstance(err, FroniusConnectionError) or err.exception_code in (
        EXC_GATEWAY_PATH,
        EXC_GATEWAY_TARGET,
    )


class _UnreachableIsInfo(logging.Filter):
    """Ausfall eines Geräts als INFO statt ERROR protokollieren.

    Der DataUpdateCoordinator von Home Assistant meldet den ersten Fehler einer
    Abfrage fest als ERROR ("Error fetching … data"), die Rückkehr als INFO.
    Für ein Gerät, das nur nicht antwortet (Datamanager-Geräte jeden Abend),
    verlangt die Qualitätsregel "log-when-unavailable" dagegen INFO. Home
    Assistant formatiert die Meldung erst später; die Ausnahme steckt daher
    noch als Objekt in record.args und lässt sich am Typ erkennen. Es wird
    nichts unterdrückt, nur die Stufe gesenkt.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno == logging.ERROR and any(
            isinstance(arg, DeviceUnreachable) for arg in record.args or ()
        ):
            record.levelno = logging.INFO
            record.levelname = logging.getLevelName(logging.INFO)
        return True


# Auf genau diesem Logger: Mit ihm werden die Koordinatoren angelegt, und ein
# Filter greift nur bei Meldungen seines eigenen Loggers, nicht bei Kindern.
_LOGGER.addFilter(_UnreachableIsInfo())

type FroniusConfigEntry = ConfigEntry[FroniusCoordinator]

STORAGE_VERSION = 1


def structure_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Speicher für die zuletzt erkannte Gerätestruktur eines Eintrags."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


def _restore_models(data: dict[str, Any]) -> dict[str, Any]:
    """JSON macht aus den Modell-IDs Zeichenketten und aus den Tupeln Listen."""
    return {
        **data,
        "models": {int(k): (v[0], v[1]) for k, v in data["models"].items()},
    }


class FroniusCoordinator(DataUpdateCoordinator[FroniusData]):
    """Fragt Wechselrichter und optional Smart Meter zyklisch ab."""

    config_entry: FroniusConfigEntry
    inverter: InverterInfo

    def __init__(
        self,
        hass: HomeAssistant,
        entry: FroniusConfigEntry,
        client: FroniusModbusClient,
        inverter_unit: int,
        meter_unit: int | None,
        extra_meter_units: list[int] | None = None,
    ) -> None:
        self.scan_interval_seconds = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=self.scan_interval_seconds),
        )
        self.client = client
        # (Host, Port) der gemeinsamen Verbindung, gesetzt beim Einrichten
        self.client_key: tuple[str, int] = ("", 0)
        # Registry-ID des Wechselrichter-Geräts (für via_device_id der Zähler)
        self.inverter_registry_id: str | None = None
        self._inverter_unit = inverter_unit
        # Hauptzähler (Werte ohne Präfix) und weitere Zähler, je eigene Unit-ID
        self._meter_unit = meter_unit
        self._meter_units: list[int] = list(
            dict.fromkeys(u for u in (meter_unit, *(extra_meter_units or [])) if u)
        )
        self.meters: dict[int, MeterInfo] = {}
        self._meter_next_retry: datetime | None = None
        self._meter_failed: set[int] = set()
        # Optionales schnelles Lesen der Netzleistung (gesetzt beim Einrichten)
        self.meter_power_coordinator: FroniusMeterPowerCoordinator | None = None
        # Bei der Einrichtung automatisch gesucht, aber keinen Zähler gefunden →
        # im Betrieb weiter suchen (erste Suche gleich bei der ersten Abfrage)
        self._meter_search = bool(entry.data.get(CONF_METER_SEARCH)) and not self._meter_units
        self._meter_next_search: datetime | None = None
        # Gerät beim Start nicht erreichbar (z. B. nachts) → mit der zuletzt
        # erkannten Struktur gestartet; nach der ersten Antwort wird neu geladen
        self.started_from_cache = False
        # Aufeinanderfolgende Fehlversuche beim Lesen des Wechselrichters
        self._inverter_failures = 0
        self._store = structure_store(hass, entry.entry_id)
        # Rückfallzeit für Vorgaben; gesetzt/wiederhergestellt von der Number-Entität
        self.revert_seconds = max(DEFAULT_REVERT_SECONDS, self.min_revert_seconds)
        # Leistung der Zwangsmodi in W; gesetzt/wiederhergestellt von der Number-Entität
        self.battery_forced_power: float | None = None
        # Zeitpunkt (monotonic) des letzten Schreibens von Vorgaben; aktive
        # Vorgaben werden nach der halben Rückfallzeit erneut geschrieben
        self._controls_written = time.monotonic()

    @property
    def meter_failed(self) -> set[int]:
        """Unit-IDs der Zähler, die bei der letzten Abfrage nicht geantwortet haben."""
        return self._meter_failed

    @property
    def meter(self) -> MeterInfo | None:
        """Hauptzähler (am Netzanschlusspunkt), falls eingerichtet und gefunden."""
        return self.meters.get(self._meter_unit) if self._meter_unit else None

    def meter_key_prefix(self, meter: MeterInfo) -> str:
        """Präfix der Werte eines Zählers: leer für den Hauptzähler, sonst "<Unit-ID>:"."""
        return "" if meter.unit_id == self._meter_unit else f"{meter.unit_id}:"

    @property
    def min_revert_seconds(self) -> int:
        """Kleinste zulässige Rückfallzeit: muss mehrere Abfragen überdauern."""
        return max(
            MIN_REVERT_SECONDS, REVERT_INTERVAL_FACTOR * self.scan_interval_seconds
        )

    @property
    def control_allowed(self) -> bool:
        """Option "Steuerung erlauben" aktiv und Gerät hat Modell 123."""
        return bool(
            self.config_entry.options.get(CONF_ALLOW_CONTROL)
        ) and sunspec.CONTROLS_MODEL in self.inverter.models

    @property
    def storage_control_allowed(self) -> bool:
        """Steuerung erlaubt und ein Speicher (Modell 124) ist vorhanden."""
        return (
            bool(self.config_entry.options.get(CONF_ALLOW_CONTROL))
            and self.inverter.has_storage
        )

    def mark_controls_written(self) -> None:
        """Vorgaben wurden gerade geschrieben (Rückfall-Timer neu gestartet)."""
        self._controls_written = time.monotonic()

    @staticmethod
    def _controls_active(values: dict[str, Any]) -> bool:
        return bool(
            values.get("power_limit_active") is True
            or values.get("feed_in_enabled") is False
            or values.get("battery_charge_limit_active")
            or values.get("battery_discharge_limit_active")
        )

    async def _async_keep_controls_alive(self, values: dict[str, Any]) -> None:
        """Aktive Vorgaben vor Ablauf der Rückfallzeit erneut schreiben.

        Laut Handbuch startet jede Modbus-Nachricht den Rückfall-Timer neu; am
        echten GEN24 endete eine Speichervorgabe trotz laufender Abfragen aber
        genau nach der Rückfallzeit. Deshalb schreibt die Integration aktive
        Vorgaben nach der halben Rückfallzeit erneut. Fällt Home Assistant aus,
        enden sie weiterhin spätestens nach der Rückfallzeit.
        """
        if not (self.control_allowed or self.storage_control_allowed):
            return
        if not self._controls_active(values):
            return
        if time.monotonic() - self._controls_written < self.revert_seconds / 2:
            return
        try:
            await self.async_apply_revert_time(values)
        except FroniusModbusError as err:
            _LOGGER.warning("Aktive Vorgaben konnten nicht erneuert werden: %s", err)
        self.mark_controls_written()

    async def async_apply_revert_time(self, values: dict[str, Any] | None = None) -> None:
        """Rückfallzeit an alle gerade aktiven Vorgaben übertragen und sie erneuern.

        Ohne das gälte ein neuer Wert erst beim nächsten Schreiben; eine laufende
        Vorgabe behielte bis dahin die alte Rückfallzeit. Grundlage ist der
        zuletzt gelesene Stand. Laut Handbuch ("Ändern der Rückkehrzeit bei
        aktiver Leistungsreduktion") wird die Zeit gesetzt und die Betriebsart
        mit Ena = 1 erneut gestartet; beim Speicher werden Grenzen und
        StorCtl_Mod neu geschrieben.
        """
        if values is None:
            values = self.data.values if self.data else {}
        revert = self.revert_seconds
        if self.control_allowed:
            percent = values.get("power_limit")
            if values.get("power_limit_active") is True and percent is not None:
                await self.client.set_power_limit(
                    self.inverter, percent, enabled=True, revert_seconds=revert
                )
            if values.get("feed_in_enabled") is False:
                await self.client.set_feed_in(
                    self.inverter, False, revert_seconds=revert
                )
        if self.storage_control_allowed and (
            values.get("battery_charge_limit_active")
            or values.get("battery_discharge_limit_active")
        ):
            await self.client.set_storage_limits(
                self.inverter, revert_seconds=revert, refresh=True
            )

    @property
    def battery_max_power(self) -> float | None:
        """Speicher-Nennleistung WChaMax in W (Bezug aller Prozentgrenzen)."""
        value = self.data.values.get("battery_max_power") if self.data else None
        return float(value) if value else None

    @property
    def battery_forced_power_watts(self) -> float | None:
        """Leistung der Zwangsmodi in W; ohne Vorgabe die halbe Nennleistung."""
        max_power = self.battery_max_power
        if max_power is None:
            return self.battery_forced_power
        if self.battery_forced_power is None:
            return round(max_power / 2)
        return min(self.battery_forced_power, max_power)

    @property
    def battery_mode(self) -> str | None:
        """Aus den gelesenen Registern erkannter Speichermodus."""
        values = self.data.values if self.data else {}
        return sunspec.detect_storage_mode(
            values.get("battery_charge_limit_active"),
            values.get("battery_discharge_limit_active"),
            values.get("battery_charge_limit"),
            values.get("battery_discharge_limit"),
        )

    async def async_set_battery_mode(self, mode: str) -> dict[str, Any]:
        """Speichermodus schreiben; gibt die geschriebenen Werte zurück."""
        percent = 0.0
        if mode in sunspec.STORAGE_FORCED_MODES:
            max_power = self.battery_max_power
            watts = self.battery_forced_power_watts
            if max_power is None or watts is None:
                raise ValueError("Speicher-Nennleistung (WChaMax) unbekannt")
            percent = min(100.0, sunspec.watts_to_percent(watts, max_power))
        charge, discharge, charge_on, discharge_on = sunspec.storage_mode_window(
            mode, percent
        )
        await self.client.set_storage_limits(
            self.inverter,
            charge_limit=charge,
            discharge_limit=discharge,
            charge_active=charge_on,
            discharge_active=discharge_on,
            revert_seconds=self.revert_seconds,
        )
        return {
            "battery_charge_limit": charge,
            "battery_discharge_limit": discharge,
            "battery_charge_limit_active": charge_on,
            "battery_discharge_limit_active": discharge_on,
        }

    async def _async_setup(self) -> None:
        """Einmalig beim ersten Refresh: Gerätestruktur erkennen."""
        entry = self.config_entry
        known = entry.data.get(CONF_SITE_REGISTERS)
        cached: dict[str, Any] = {}
        try:
            self.inverter = await self.client.read_inverter_info(
                self._inverter_unit, site_registers=known
            )
        except FroniusModbusError as err:
            cached = await self._store.async_load() or {}
            if "inverter" not in cached:
                raise UpdateFailed(f"Wechselrichter nicht erkannt: {err}") from err
            # Wechselrichter schläft (nachts) oder ist kurz nicht erreichbar: mit der
            # zuletzt erkannten Struktur starten, damit die Entitäten vorhanden sind
            self.inverter = InverterInfo(**_restore_models(cached["inverter"]))
            self.started_from_cache = True
            # Gerät antwortet nur nicht (nachts üblich) → INFO wie beim Ausfall im
            # Betrieb (Regel log-when-unavailable); eine Fehlerantwort bleibt WARNING
            _LOGGER.log(
                logging.INFO if _is_unreachable(err) else logging.WARNING,
                "Wechselrichter antwortet nicht (%s); Start mit der zuletzt erkannten "
                "Gerätestruktur. Die Entitäten bleiben bis zur ersten Antwort "
                "nicht verfügbar",
                err,
            )
        serial = self.inverter.serial_number
        if (
            not self.started_from_cache
            and entry.unique_id
            and serial
            and serial != entry.unique_id
        ):
            # Datamanager: Ersatzwert (PMC/UID) statt Seriennummer oder umgekehrt;
            # Gerät und Entitäten behalten die Kennung aus der Einrichtung
            _LOGGER.warning(
                "Wechselrichter meldet die Seriennummer %s statt %s (beim Einrichten). "
                "Der Datamanager liefert je nach Gerät und Startzeitpunkt einen "
                "Ersatzwert; Gerät und Entitäten bleiben unverändert",
                serial,
                entry.unique_id,
            )
        if (
            not self.started_from_cache
            and known is None
            and self.inverter.site_registers_confirmed
        ):
            # Einträge aus älteren Versionen: eindeutiges Ergebnis nachtragen, damit
            # ein späterer vorübergehender Fehler den Gerätetyp nicht mehr ändert.
            # Läuft vor dem Registrieren des Update-Listeners → kein Neuladen.
            self.hass.config_entries.async_update_entry(
                entry,
                data={
                    **entry.data,
                    CONF_SITE_REGISTERS: self.inverter.has_site_registers,
                },
            )

        cached_meters = cached.get("meters", {})
        for unit in self._meter_units:
            try:
                self.meters[unit] = await self.client.read_meter_info(unit)
            except FroniusModbusError as err:
                if self.started_from_cache and str(unit) in cached_meters:
                    self.meters[unit] = MeterInfo(
                        **_restore_models(cached_meters[str(unit)])
                    )
                    continue
                # Zähler fehlt: Wechselrichter trotzdem einrichten, später erneut suchen
                _LOGGER.warning(
                    "Smart Meter unter Unit-ID %s nicht gefunden: %s. "
                    "Die Suche wird alle %s Minuten wiederholt",
                    unit,
                    err,
                    int(METER_RETRY_INTERVAL.total_seconds() // 60),
                )
                self._meter_next_retry = dt_util.utcnow() + METER_RETRY_INTERVAL

        if not self.started_from_cache:
            # Zähler, die gerade fehlen, aus dem bisherigen Stand behalten
            previous = (await self._store.async_load() or {}).get("meters", {})
            await self._store.async_save(
                {
                    "inverter": asdict(self.inverter),
                    "meters": {
                        **{
                            unit: data
                            for unit, data in previous.items()
                            if int(unit) in self._meter_units
                        },
                        **{str(u): asdict(m) for u, m in self.meters.items()},
                    },
                }
            )

    async def _async_retry_meter(self) -> None:
        """Beim Start nicht gefundene Zähler erneut suchen.

        Wird einer gefunden, lädt der Eintrag neu, damit seine Entitäten
        angelegt werden.
        """
        now = dt_util.utcnow()
        if self._meter_next_retry is None or now < self._meter_next_retry:
            return
        self._meter_next_retry = now + METER_RETRY_INTERVAL
        found = False
        for unit in self._meter_units:
            if unit in self.meters:
                continue
            try:
                await self.client.read_meter_info(unit)
            except FroniusModbusError as err:
                _LOGGER.debug(
                    "Smart Meter unter Unit-ID %s weiterhin nicht gefunden: %s",
                    unit,
                    err,
                )
                continue
            _LOGGER.info(
                "Smart Meter unter Unit-ID %s gefunden, Eintrag wird neu geladen", unit
            )
            found = True
        if found:
            self._meter_next_retry = None
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    async def _async_search_meter(self) -> None:
        """Smart Meter suchen, der bei der Einrichtung nicht gefunden wurde.

        Nur die Unit-ID des Gerätetyps (GEN24 200, Datamanager 240), ein Versuch
        je Intervall. Gefunden → im Eintrag fest eintragen und neu laden.
        """
        now = dt_util.utcnow()
        if self._meter_next_search is not None and now < self._meter_next_search:
            return
        self._meter_next_search = now + METER_SEARCH_INTERVAL
        entry = self.config_entry
        host = entry.data.get(CONF_HOST)
        if any(
            other.entry_id != entry.entry_id
            and other.data.get(CONF_HOST) == host
            and other.data.get(CONF_METER_UNIT_ID)
            for other in self.hass.config_entries.async_entries(DOMAIN)
        ):
            # Zähler am selben Datamanager gehört schon einem anderen Eintrag
            self._meter_search = False
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_METER_SEARCH: False}
            )
            return
        unit = (
            METER_UNIT_ID_DATAMANAGER
            if self.inverter.has_site_registers
            else METER_UNIT_ID_GEN24
        )
        try:
            await self.client.read_meter_info(unit)
        except FroniusModbusError as err:
            _LOGGER.debug("Smart Meter unter Unit-ID %s nicht gefunden: %s", unit, err)
            return
        _LOGGER.info(
            "Smart Meter unter Unit-ID %s gefunden, wird eingetragen; "
            "Eintrag wird neu geladen",
            unit,
        )
        self._meter_search = False
        self.hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_METER_UNIT_ID: unit, CONF_METER_SEARCH: False},
        )
        self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def _async_update_data(self) -> FroniusData:
        data = FroniusData()
        try:
            data.values.update(await self.client.read_inverter_data(self.inverter))
        except FroniusModbusError as err:
            self._inverter_failures += 1
            datamanager = self.inverter.has_site_registers
            if self._inverter_failures == OFFLINE_FAILURE_THRESHOLD:
                # Home Assistant meldet nur den ersten Fehler; die Umstellung
                # auf seltenere Abfragen genügt als Info
                interval = (
                    OFFLINE_SCAN_INTERVAL
                    if datamanager
                    else OFFLINE_SCAN_INTERVAL_ALWAYS_ON
                )
                self.update_interval = interval
                minutes = int(interval.total_seconds() // 60)
                _LOGGER.info(
                    "Wechselrichter antwortet weiterhin nicht; Abfrage nur noch %s, "
                    "bis er wieder antwortet",
                    "jede Minute" if minutes == 1 else f"alle {minutes} Minuten",
                )
            if _is_unreachable(err):
                # Datamanager-Geräte schalten jeden Abend ab; GEN24/Tauro/Verto
                # laufen durch, dort deutet es auf Netzwerk oder Neustart hin
                hint = (
                    "bei Datamanager-Geräten nachts üblich"
                    if datamanager
                    else "Netzwerk oder Neustart des Wechselrichters?"
                )
                raise DeviceUnreachable(
                    f"Wechselrichter antwortet nicht ({hint}): {err}"
                ) from err
            raise UpdateFailed(f"Fehler beim Lesen des Wechselrichters: {err}") from err
        if self._inverter_failures >= OFFLINE_FAILURE_THRESHOLD:
            self.update_interval = timedelta(seconds=self.scan_interval_seconds)
            _LOGGER.info(
                "Wechselrichter antwortet wieder; Abfrage wieder alle %s Sekunden",
                self.scan_interval_seconds,
            )
        self._inverter_failures = 0
        await self._async_keep_controls_alive(data.values)

        for unit, meter in self.meters.items():
            prefix = self.meter_key_prefix(meter)
            try:
                values = await self.client.read_meter_data(meter)
            except FroniusModbusError as err:
                # Entitäten dieses Zählers werden unavailable, der Rest bleibt verfügbar
                if unit not in self._meter_failed:
                    _LOGGER.warning(
                        "Smart Meter (Unit-ID %s) antwortet nicht: %s", unit, err
                    )
                    self._meter_failed.add(unit)
            else:
                data.values.update({f"{prefix}{k}": v for k, v in values.items()})
                if unit in self._meter_failed:
                    _LOGGER.info("Smart Meter (Unit-ID %s) antwortet wieder", unit)
                    self._meter_failed.discard(unit)
        if self.started_from_cache:
            # Gerät antwortet wieder → Struktur frisch erkennen (Firmware, Module,
            # Zähler können sich geändert haben) und Entitäten neu anlegen. Erst
            # jetzt, nach allen Abfragen: Das Neuladen schließt die Verbindung.
            self.started_from_cache = False
            _LOGGER.info("Wechselrichter antwortet wieder, Eintrag wird neu geladen")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        elif len(self.meters) < len(self._meter_units):
            await self._async_retry_meter()
        elif self._meter_search:
            await self._async_search_meter()
        return data


class FroniusMeterPowerCoordinator(DataUpdateCoordinator[float | None]):
    """Liest nur die Netzleistung des Hauptzählers, in kurzem Abstand.

    Optional (Option "Netzleistung schnell lesen"), z. B. für eine
    Batteriesteuerung, die Einspeisung und Bezug folgt. Die Abfragen laufen über
    dieselbe Verbindung und denselben Lock wie die normale Abfrage, also strikt
    nacheinander. Antwortet der Wechselrichter oder der Zähler in der normalen
    Abfrage nicht, setzt das schnelle Lesen aus, bis er wieder antwortet.
    """

    config_entry: FroniusConfigEntry

    def __init__(self, main: FroniusCoordinator, interval_seconds: int) -> None:
        super().__init__(
            main.hass,
            _LOGGER,
            config_entry=main.config_entry,
            name=f"{DOMAIN}_meter_power",
            update_interval=timedelta(seconds=interval_seconds),
        )
        self.main = main

    async def _async_update_data(self) -> float | None:
        main, meter = self.main, self.main.meter
        if (
            meter is None
            or not main.last_update_success
            or meter.unit_id in main.meter_failed
        ):
            # Wert der normalen Abfrage verwenden (die Entität ist dann ohnehin
            # nicht verfügbar oder zeigt den zuletzt normal gelesenen Wert)
            return None
        try:
            return await main.client.read_meter_power(meter)
        except FroniusModbusError as err:
            if _is_unreachable(err):
                raise DeviceUnreachable(f"Smart Meter antwortet nicht: {err}") from err
            raise UpdateFailed(f"Fehler beim Lesen der Netzleistung: {err}") from err
