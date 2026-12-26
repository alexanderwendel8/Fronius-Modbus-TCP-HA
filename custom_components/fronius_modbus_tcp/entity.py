"""Basisklasse für alle Entitäten der Integration."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import FroniusModbusError, MeterInfo
from .const import DOMAIN, MANUFACTURER
from .coordinator import FroniusCoordinator

_LOGGER = logging.getLogger(__name__)

# Zuordnung Zähler → Wechselrichter: Neuere Home-Assistant-Versionen erwarten
# via_device_id (die Registry-ID des Wechselrichter-Geräts); via_device mit der
# Kennung ist dort veraltet (Entfernung laut Core in 2027.8). Ältere Versionen
# wie 2026.2 kennen nur via_device.
VIA_DEVICE_ID = "via_device_id" in DeviceInfo.__annotations__

# DeviceInfo ist bis Home Assistant 2026.11 ein TypedDict, ab 2026.12 eine Dataclass;
# Lesen per Schlüssel, .get() und .update() sind dort veraltet (Entfernung 2027.12).
# Die Felder werden daher als normales dict gesammelt und nur einmal übergeben –
# an DeviceInfo(...) bzw. async_get_or_create(...), was in beiden Versionen geht.
_make_device_info = cast(Callable[..., DeviceInfo], DeviceInfo)


def inverter_device_id(coordinator: FroniusCoordinator) -> str:
    """Feste Kennung des Wechselrichters für Gerät und Entitäten.

    Vorrang hat die beim Einrichten gespeicherte Seriennummer (unique_id des
    Eintrags): Am Datamanager meldet das Common Model je nach Gerät und
    Startzeitpunkt ersatzweise die Seriennummer der Steuerung (PMC) oder eine
    interne UID, und der Wert kann im Betrieb wechseln (beim Symo Hybrid immer
    ein Ersatzwert). Bei bisherigen Einträgen ist beides identisch.
    """
    entry = coordinator.config_entry
    return entry.unique_id or coordinator.inverter.serial_number or entry.entry_id


def inverter_device_fields(coordinator: FroniusCoordinator) -> dict[str, Any]:
    """Geräteangaben des Wechselrichters (für Entitäten und ausdrückliches Anlegen)."""
    inverter = coordinator.inverter
    return {
        "identifiers": {(DOMAIN, inverter_device_id(coordinator))},
        "name": inverter.model or "Fronius Wechselrichter",
        "manufacturer": inverter.manufacturer or MANUFACTURER,
        "model": inverter.model or None,
        "sw_version": inverter.version or None,
        "serial_number": inverter.serial_number or None,
    }


def inverter_device_info(coordinator: FroniusCoordinator) -> DeviceInfo:
    """DeviceInfo des Wechselrichters für die Entitäten."""
    return _make_device_info(**inverter_device_fields(coordinator))


def meter_device_id(coordinator: FroniusCoordinator, meter: MeterInfo) -> str:
    """Geräte-ID eines Zählers; ohne Seriennummer über Eintrag und Unit-ID."""
    if meter.serial_number:
        return f"meter_{meter.serial_number}"
    suffix = "" if meter is coordinator.meter else f"_{meter.unit_id}"
    return f"{coordinator.config_entry.entry_id}_meter{suffix}"


class FroniusEntity(CoordinatorEntity[FroniusCoordinator]):
    """Gemeinsame Geräte-Zuordnung, Namensgebung und Verfügbarkeit."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FroniusCoordinator,
        key: str,
        meter: MeterInfo | None = None,
    ) -> None:
        """meter: Zähler, zu dem die Entität gehört; None = Wechselrichter."""
        super().__init__(coordinator)
        self._key = key
        # Schlüssel in den gelesenen Werten; weitere Zähler tragen ein Präfix
        self._data_key = key
        if meter is not None:
            primary = meter is coordinator.meter
            self._data_key = f"{coordinator.meter_key_prefix(meter)}{key}"
            device_id = meter_device_id(coordinator, meter)
            name = meter.model or "Smart Meter"
            fields: dict[str, Any] = {
                "identifiers": {(DOMAIN, device_id)},
                # gleiche Modelle unterscheidbar machen
                "name": name if primary else f"{name} ({meter.unit_id})",
                "manufacturer": meter.manufacturer or MANUFACTURER,
                "model": meter.model or None,
                "sw_version": meter.version or None,
                "serial_number": meter.serial_number or None,
            }
            # Der Schlüssel hängt von der Home-Assistant-Version ab
            if VIA_DEVICE_ID and coordinator.inverter_registry_id:
                fields["via_device_id"] = coordinator.inverter_registry_id
            else:
                fields["via_device"] = (DOMAIN, inverter_device_id(coordinator))
            self._attr_device_info = _make_device_info(**fields)
        else:
            device_id = inverter_device_id(coordinator)
            self._attr_device_info = inverter_device_info(coordinator)
        self._attr_unique_id = f"{device_id}_{key}"

    @property
    def available(self) -> bool:
        # Fehlt der Schlüssel (z. B. Smart Meter antwortet nicht) → nicht verfügbar
        return (
            super().available
            and self.coordinator.data is not None
            and self._data_key in self.coordinator.data.values
        )


def drop_unsupported[EntityT: FroniusEntity](
    hass: HomeAssistant,
    coordinator: FroniusCoordinator,
    platform: str,
    entities: Sequence[EntityT],
) -> list[EntityT]:
    """Entitäten weglassen, deren Wert das Gerät als "nicht unterstützt" meldet.

    Betrifft nur Beschreibungen mit skip_if_unsupported=True, und nur wenn der
    Wert gelesen wurde (Schlüssel vorhanden) und None ist – fehlt der Schlüssel,
    ist das Lesen fehlgeschlagen (z. B. Smart Meter antwortet nicht) und die
    Entität bleibt erhalten.

    Eine Entität, die für diesen Eintrag schon einmal angelegt wurde, hat früher
    einen Wert geliefert. Fehlt er jetzt, ist das vorübergehend (Nacht, Neustart
    des Geräts): Sie wird weiter angelegt und zeigt "unbekannt", damit Name,
    Entitäts-ID und Einstellungen des Nutzers nicht verloren gehen. Verwaiste
    Registry-Einträge ohne Bezug zu diesem Eintrag werden entfernt.
    """
    values = coordinator.data.values if coordinator.data else {}
    registry = er.async_get(hass)
    kept: list[EntityT] = []
    for entity in entities:
        desc = entity.entity_description
        key = entity._data_key  # Schlüssel inkl. Zähler-Präfix
        # Ohne Daten (Start mit gespeicherter Struktur, Gerät schläft) ist unbekannt,
        # ob ein optionaler Wert unterstützt wird → nur bereits bekannte anlegen
        unknown = coordinator.data is None
        if getattr(desc, "skip_if_unsupported", False) and (
            unknown or (key in values and values[key] is None)
        ):
            entity_id = registry.async_get_entity_id(
                platform, DOMAIN, entity.unique_id or ""
            )
            known = entity_id is not None and (
                (reg_entry := registry.async_get(entity_id)) is not None
                and reg_entry.config_entry_id == coordinator.config_entry.entry_id
            )
            if not known:
                _LOGGER.debug(
                    "%s %s nicht unterstützt, wird nicht angelegt", platform, key
                )
                if entity_id:
                    registry.async_remove(entity_id)
                continue
            _LOGGER.debug(
                "%s %s liefert gerade keinen Wert, bleibt erhalten", platform, key
            )
        kept.append(entity)
    return kept


# Anzeige-Entitäten, die bei erlaubter Steuerung durch schaltbare ersetzt werden
REPLACED_BY_CONTROLS: dict[str, set[str]] = {
    "sensor": {"power_limit"},
    "binary_sensor": {"power_limit_active", "feed_in_enabled"},
}
# … und zusätzlich, wenn ein Speicher gesteuert werden kann (Modell 124)
REPLACED_BY_STORAGE_CONTROLS: dict[str, set[str]] = {
    "sensor": {
        "battery_charge_limit",
        "battery_discharge_limit",
        "battery_min_reserve",
        "battery_grid_charging",
    },
}


def remove_replaced(
    hass: HomeAssistant, coordinator: FroniusCoordinator, platform: str
) -> set[str]:
    """Registry-Einträge der ersetzten Anzeige-Entitäten entfernen.

    Gibt die Schlüssel zurück, die die Plattform nicht anlegen soll.
    """
    keys: set[str] = set()
    if coordinator.control_allowed:
        keys |= REPLACED_BY_CONTROLS.get(platform, set())
    if coordinator.storage_control_allowed:
        keys |= REPLACED_BY_STORAGE_CONTROLS.get(platform, set())
    registry = er.async_get(hass)
    for key in keys:
        unique_id = f"{inverter_device_id(coordinator)}_{key}"
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
            registry.async_remove(entity_id)
    return keys


def remove_stale_controls(
    hass: HomeAssistant,
    coordinator: FroniusCoordinator,
    platform: str,
    entities: Sequence[Entity],
) -> None:
    """Steuer-Entitäten aus der Registry entfernen, die nicht mehr angelegt werden.

    Die Plattformen number, switch und button enthalten nur Steuer-Entitäten. Wird
    "Steuerung erlauben" ausgeschaltet (oder entfällt der Speicher), legen sie
    weniger an; ohne Aufräumen blieben die alten Einträge dauerhaft "unavailable".
    """
    registry = er.async_get(hass)
    keep = {entity.unique_id for entity in entities}
    for reg_entry in er.async_entries_for_config_entry(
        registry, coordinator.config_entry.entry_id
    ):
        if reg_entry.domain == platform and reg_entry.unique_id not in keep:
            _LOGGER.debug("%s entfällt (Steuerung aus)", reg_entry.entity_id)
            registry.async_remove(reg_entry.entity_id)


async def async_write(
    coordinator: FroniusCoordinator,
    action: Awaitable[dict[str, Any] | None],
    written: dict[str, Any] | None = None,
) -> None:
    """Schreibvorgang ausführen, Fehler verständlich melden, Werte neu lesen.

    `written`: geschriebene Werte, die sofort angezeigt werden – sonst springt
    ein Schalter bis zur nächsten (gebündelten) Abfrage auf den alten Zustand.
    Gibt die Aktion selbst ein dict zurück, kommt es dazu.
    """
    try:
        result = await action
    except (FroniusModbusError, ValueError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="write_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    coordinator.mark_controls_written()
    if result:
        written = {**(written or {}), **result}
    if written and coordinator.data is not None:
        coordinator.data.values.update(written)
        coordinator.async_update_listeners()
    await coordinator.async_request_refresh()
