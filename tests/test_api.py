"""Tests für Modbus-Client und Dekodierung gegen simulierte Fronius-Geräte."""

from __future__ import annotations

import pytest

from custom_components.fronius_modbus_tcp import sunspec
from custom_components.fronius_modbus_tcp.api import (
    FroniusConnectionError,
    FroniusModbusClient,
    FroniusModbusError,
    async_detect_meter,
)

from . import simulator as sim


@pytest.fixture
async def gen24(socket_enabled):
    server = sim.FroniusSimulator({1: sim.gen24_plus_float(), 200: sim.meter_213()})
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
async def datamanager(socket_enabled):
    server = sim.FroniusSimulator(
        {
            1: (sim.datamanager_hybrid_int(), sim.fronius_registers(day=0)),
            240: sim.meter_203(),
        }
    )
    await server.start()
    yield server
    await server.stop()


async def test_gen24_plus(gen24) -> None:
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        info = await client.read_inverter_info(1)
        assert info.model == "Symo GEN24 10.0 Plus"
        assert info.inverter_model == 113 and info.phases == 3
        assert info.has_storage and not info.hybrid_storage
        assert not info.has_site_registers  # GEN24: keine Fronius-Register
        assert info.mppt_roles == [
            sunspec.ROLE_PV,
            sunspec.ROLE_PV,
            sunspec.ROLE_BATTERY_CHARGE,
            sunspec.ROLE_BATTERY_DISCHARGE,
        ]

        v = await client.read_inverter_data(info)
        assert v["ac_power"] == 3333.3
        assert v["dc_current"] is None  # mehrere DC-Eingänge → nicht unterstützt
        assert v["mppt_1_dc_power"] == 1680 and v["mppt_2_dc_power"] == 1590
        assert "mppt_3_dc_power" not in v  # Batteriemodul ist kein PV-String
        assert v["pv_power"] == 3270
        assert v["pv_current"] == 8.1  # 4,12 A + 3,98 A
        assert v["battery_discharge_power"] == 1440
        assert v["battery_charge_power"] == 0
        assert v["battery_power"] == 1440  # positiv = Entladen
        assert v["battery_voltage"] == 480.0
        assert v["battery_charge_energy"] == 111111
        assert v["battery_discharge_energy"] == 222222
        assert v["battery_soc"] == 54.2
        assert v["battery_state"] == "charging"
        assert v["battery_min_reserve"] == 10.0
        assert v["battery_grid_charging"] == "grid"
        assert v["battery_max_power"] == 10000

        # Modell 120: Nennwerte, einmal beim Start gelesen
        assert info.nameplate["rated_power"] == 10000
        assert v["rated_power"] == 10000
        assert v["rated_current"] == 14.5
        assert v["battery_capacity"] == 10240
        assert v["battery_max_charge_power"] == 10000

        # Modell 122: genauer Energiezähler und Isolationswiderstand (1500 × 10³ Ω)
        assert v["ac_energy_lifetime"] == 12_345_679
        assert v["isolation_resistance"] == 1_500_000

        # Evt1 (SunSpec): Übertemperatur + AC-Überspannung
        assert v["events"] == 0x0480
        assert v["event_message"] == "Over temperature; AC voltage above limit"

        # EvtVnd1 (Sicht "Customer"): Bit 1 = Warnung, kein Fehler
        assert v["warning_active"] is True
        assert v["error_active"] is False
        assert "vendor_events" not in v

        # Modell 123 (nur lesend): Drosselung auf 70 % aktiv
        assert v["power_limit"] == 70.0
        assert v["power_limit_active"] is True
        assert v["feed_in_enabled"] is True
        assert v["pf_setpoint"] == -0.95
        assert v["pf_control_active"] is False
        assert v["var_limit"] == 0

        meter = await client.read_meter_info(200)
        assert meter.meter_model == 213 and meter.options == "<primary>"
        m = await client.read_meter_data(meter)
        assert m["meter_power"] == -1500.0
        assert m["meter_energy_import"] == 3_000_000
        assert m["meter_energy_export"] == 5_000_000
        assert m["meter_voltage_an"] == 230.0
        assert m["meter_power_factor"] == -0.95
        assert m["meter_apparent_power"] == 1600.0
    finally:
        await client.close()


async def test_datamanager_symo_hybrid(datamanager) -> None:
    client = FroniusModbusClient("127.0.0.1", datamanager.port)
    try:
        info = await client.read_inverter_info(1)
        assert info.inverter_model == 103
        assert info.hybrid_storage
        assert info.mppt_roles == [sunspec.ROLE_PV, sunspec.ROLE_BATTERY_HYBRID]

        # DCW = 1000 = PV 2000 − Bat 1000 → Laden
        v = await client.read_inverter_data(info)
        assert v["pv_power"] == 2000
        assert v["battery_power"] == -1000
        assert v["battery_charge_power"] == 1000
        assert v["battery_discharge_power"] == 0
        assert v["battery_soc"] == 80.0
        assert v["battery_grid_charging"] == "pv"
        assert "battery_charge_energy" not in v

        # Fronius-Register (Datamanager): Anlagensummen, Tagesenergie 0 ist gültig
        assert info.has_site_registers
        assert v["site_power"] == 2000
        assert v["site_energy_day"] == 0
        assert v["site_energy_year"] == 1_234_567
        assert v["site_energy_total"] == 9_330_290
        assert v["state_code"] == 0
        assert v["state_message"] == "OK"
        # Modell 122 beim Datamanager nicht unterstützt
        assert v["ac_energy_lifetime"] is None
        assert v["isolation_resistance"] is None

        # Keine Fehlerklassen aktiv
        assert v["error_active"] is False
        assert v["vendor_events"] == "OK"
        assert "warning_active" not in v

        meter = await client.read_meter_info(240)
        m = await client.read_meter_data(meter)
        assert m["meter_power"] == 1500
        assert m["meter_current"] == 12.0
        assert m["meter_voltage_an"] == 230.0
        assert m["meter_frequency"] == 50.0
        assert m["meter_power_factor"] == 0.95
        assert m["meter_energy_import"] == 3_000_000
    finally:
        await client.close()


def test_hybrid_discharge_direction() -> None:
    modules = [
        {"dc_current": 5.0, "dc_voltage": 400.0, "dc_power": 2000.0, "dc_energy": None},
        {"dc_current": 2.0, "dc_voltage": 490.0, "dc_power": 1000.0, "dc_energy": None},
    ]
    roles = [sunspec.ROLE_PV, sunspec.ROLE_BATTERY_HYBRID]
    v = sunspec.combine_mppt(modules, roles, inverter_dc_power=3000.0)
    assert v["battery_power"] == 1000.0
    assert v["battery_discharge_power"] == 1000.0
    assert v["battery_charge_power"] == 0.0
    # Ohne DC-Gesamtleistung ist die Richtung unbekannt
    v = sunspec.combine_mppt(modules, roles, inverter_dc_power=None)
    assert v["battery_power"] is None


def test_storage_without_battery() -> None:
    regs = [0] + [0xFFFF] * 23  # US-Gerät ohne Batterie: WChaMax = 0
    assert not sunspec.storage_available(regs)
    assert not sunspec.storage_available([0xFFFF] * 24)


async def test_detect_meter(gen24, datamanager) -> None:
    meter = await async_detect_meter("127.0.0.1", gen24.port, [200, 240])
    assert meter is not None and meter.unit_id == 200
    meter = await async_detect_meter("127.0.0.1", datamanager.port, [200, 240])
    assert meter is not None and meter.unit_id == 240
    assert await async_detect_meter("127.0.0.1", gen24.port, [201]) is None


async def test_read_meter_power(gen24, datamanager) -> None:
    """Nur die Gesamtleistung lesen: float (GEN24) und int+SF (Datamanager)."""
    for server, unit, expected in ((gen24, 200, -1500.0), (datamanager, 240, 1500.0)):
        client = FroniusModbusClient("127.0.0.1", server.port)
        try:
            meter = await client.read_meter_info(unit)
            assert await client.read_meter_power(meter) == expected
            assert (await client.read_meter_data(meter))["meter_power"] == expected
        finally:
            await client.close()


def test_state_code_text() -> None:
    from custom_components.fronius_modbus_tcp import state_codes

    symo = state_codes.table_for_model("Symo 3.0-3-M")
    assert sunspec.parse_fronius_state_code(306, symo) == {
        "state_code": 306,
        "state_message": "Power Low",
    }
    # IG Plus hat eigene Texte
    igplus = state_codes.table_for_model("IG Plus 50 V-1")
    assert sunspec.parse_fronius_state_code(307, igplus)["state_message"] == "DC Low"
    # Unbekannte Familie → alle Tabellen; unbekannter Code → Nummer
    other = state_codes.table_for_model("Eco 25.0-3-S")
    assert sunspec.parse_fronius_state_code(306, other)["state_message"] == "Power Low"
    assert sunspec.parse_fronius_state_code(9999, other)["state_message"] == "State code 9999"
    # Nicht unterstützt
    assert sunspec.parse_fronius_state_code(0xFFFF, other)["state_code"] is None


def test_vendor_event_classes() -> None:
    from custom_components.fronius_modbus_tcp import state_codes

    symo = state_codes.events_for_model("Symo 3.0-3-M")
    v = sunspec.parse_vendor_event_classes([0x20, 0x4, 0, 0], symo)
    assert v == {"error_active": True, "vendor_events": "Power low; 24h no feed in"}
    # Familienspezifisch: EvtVnd2 0x8 heißt beim Primo anders als beim Symo
    primo = state_codes.events_for_model("Primo 5.0-1")
    assert sunspec.parse_vendor_event_classes([0, 0x8, 0, 0], primo)["vendor_events"] == (
        "No communication with filter"
    )
    assert sunspec.parse_vendor_event_classes([0, 0x8, 0, 0], symo)["vendor_events"] == (
        "Faulty plug connections"
    )
    # Abend/Morgen: Power low (306) und DC low sichtbar, aber kein Fehler
    v = sunspec.parse_vendor_event_classes([0x20 | 0x40, 0, 0, 0], symo)
    assert v == {"error_active": False, "vendor_events": "Power low; DC low"}
    # Zusammen mit einer echten Fehlerklasse → Fehler
    v = sunspec.parse_vendor_event_classes([0x20 | 0x4, 0, 0, 0], symo)
    assert v["error_active"] is True
    # Unbekanntes Bit, nicht unterstützt
    assert sunspec.parse_vendor_event_classes([0, 0, 0, 0x10], symo)["vendor_events"] == (
        "EvtVnd4 0x10"
    )
    assert sunspec.parse_vendor_event_classes([None] * 4, symo)["error_active"] is None


def test_severity_events() -> None:
    assert sunspec.parse_severity_events([0b001, 0, 0, 0]) == {
        "error_active": True,
        "warning_active": False,
    }
    assert sunspec.parse_severity_events([None, 0, 0, 0])["error_active"] is None


def test_event_message() -> None:
    assert sunspec.parse_event_message(0) == {"event_message": "OK"}
    assert sunspec.parse_event_message(0x0001) == {"event_message": "Ground fault"}
    assert sunspec.parse_event_message(0x10000)["event_message"] == "Evt1 0x10000"
    assert sunspec.parse_event_message(None) == {"event_message": None}


# --- Schreiben (Steuerung) -----------------------------------------------------


def test_encode_power_limit() -> None:
    # Handbuch-Beispiel: 80 % bei SF −2, ohne Zeitvorgaben → 8000, 0, 0, 0, 1
    assert sunspec.encode_power_limit(80, -2, 0, True) == [8000, 0, 0, 0, 1]
    assert sunspec.encode_power_limit(55.5, -2, 300, False) == [5550, 0, 300, 0, 0]
    with pytest.raises(ValueError):
        sunspec.encode_power_limit(101, -2, 300, True)
    with pytest.raises(ValueError):
        sunspec.encode_power_limit(50, None, 300, True)
    assert sunspec.encode_feed_in(False, 300) == [0, 300, 0]
    assert sunspec.encode_feed_in(True, 300) == [0, 0, 1]


async def test_write_controls(gen24) -> None:
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        info = await client.read_inverter_info(1)
        start = info.models[sunspec.CONTROLS_MODEL][0]

        await client.set_power_limit(info, 55, enabled=True, revert_seconds=600)
        v = await client.read_inverter_data(info)
        assert v["power_limit"] == 55.0 and v["power_limit_active"] is True
        # WMaxLimPct_RvrtTms gesetzt
        assert (await client.read(1, start + 5, 1)) == [600]

        await client.disable_power_limit(info)
        v = await client.read_inverter_data(info)
        assert v["power_limit_active"] is False and v["power_limit"] == 55.0

        await client.set_feed_in(info, False, revert_seconds=300)
        v = await client.read_inverter_data(info)
        assert v["feed_in_enabled"] is False
        assert (await client.read(1, start, 3)) == [0, 300, 0]
        await client.set_feed_in(info, True, revert_seconds=300)
        assert (await client.read_inverter_data(info))["feed_in_enabled"] is True

        # GEN24 hat keine Fronius-Register
        with pytest.raises(FroniusModbusError):
            await client.reset_events(info)
    finally:
        await client.close()


async def test_reset_events_datamanager(datamanager) -> None:
    client = FroniusModbusClient("127.0.0.1", datamanager.port)
    try:
        info = await client.read_inverter_info(1)
        await client.reset_events(info)
        assert (await client.read(1, sunspec.FRONIUS_RESET_EVENTS_ADDRESS, 1)) == [0xFFFF]
    finally:
        await client.close()


def _failing_site_read(client: FroniusModbusClient, errors: list[Exception]):
    """client.read so ersetzen, dass Lesen ab Register 500 die Fehler der Reihe nach wirft."""
    real_read = client.read
    calls: list[int] = []

    async def read(unit: int, address: int, count: int) -> list[int]:
        if address == sunspec.FRONIUS_SITE_ADDRESS:
            calls.append(address)
            if errors:
                raise errors.pop(0)
        return await real_read(unit, address, count)

    client.read = read  # type: ignore[method-assign]
    return calls


async def test_site_registers_absent_is_confirmed(gen24) -> None:
    """GEN24: Fehlerantwort "unzulässige Adresse" → eindeutig keine Fronius-Register."""
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        info = await client.read_inverter_info(1)
        assert not info.has_site_registers
        assert info.site_registers_confirmed
    finally:
        await client.close()


async def test_site_registers_transient_error_retried(datamanager) -> None:
    """Vorübergehender Modbus-Fehler darf den Datamanager nicht zum GEN24 machen."""
    client = FroniusModbusClient("127.0.0.1", datamanager.port)
    calls = _failing_site_read(client, [FroniusModbusError("busy", 6)])
    try:
        info = await client.read_inverter_info(1)
        assert info.has_site_registers
        assert info.site_registers_confirmed
        assert len(calls) == 2
    finally:
        await client.close()


async def test_site_registers_persistent_error_raises(datamanager) -> None:
    """Bleibt der Fehler bestehen, schlägt die Erkennung fehl (später neuer Versuch)."""
    client = FroniusModbusClient("127.0.0.1", datamanager.port)
    _failing_site_read(
        client, [FroniusModbusError("busy", 6), FroniusModbusError("busy", 6)]
    )
    try:
        with pytest.raises(FroniusModbusError, match="nicht prüfbar"):
            await client.read_inverter_info(1)
    finally:
        await client.close()


async def test_site_registers_no_answer_not_confirmed(gen24) -> None:
    """Keine Antwort auf Register 500, Gerät sonst erreichbar → nicht vorhanden, nicht eindeutig."""
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    _failing_site_read(client, [FroniusConnectionError("timeout")])
    try:
        info = await client.read_inverter_info(1)
        assert not info.has_site_registers
        assert not info.site_registers_confirmed
    finally:
        await client.close()


async def test_site_registers_known_skips_probe(gen24) -> None:
    """Gespeichertes Ergebnis wird übernommen, ohne das Gerät erneut zu prüfen."""
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    calls = _failing_site_read(client, [])
    try:
        info = await client.read_inverter_info(1, site_registers=True)
        assert info.has_site_registers
        assert calls == []
    finally:
        await client.close()


def _truncated(model_regs: list[int], length: int) -> list[int]:
    """Modell (ID, L, Rumpf) auf einen kürzeren Rumpf kürzen."""
    return sim.model(model_regs[0], model_regs[2 : 2 + length])


async def _serve(device: list[int]):
    server = sim.FroniusSimulator({1: device})
    await server.start()
    return server


async def test_short_optional_models_are_ignored(socket_enabled, caplog) -> None:
    """Zu kurze Modelle 122/123 und unvollständiges Modell 160 → übersprungen, Rest läuft."""
    mppt = sim.mppt_160([("MPPT 1", 412, 4050, 1680, 1), ("MPPT 2", 398, 3980, 1590, 2)])
    server = await _serve(
        sim.device(
            sim.common("Fronius", "Symo GEN24 10.0", "1.36.5-1", "55555555"),
            sim.inverter_113(),
            _truncated(sim.status_122(act_wh=1), 10),
            _truncated(sim.controls_123(), 8),
            _truncated(mppt, 30),  # Kopf kündigt 2 Module an, nur eines vollständig
        )
    )
    client = FroniusModbusClient("127.0.0.1", server.port)
    try:
        info = await client.read_inverter_info(1)
        assert info.inverter_model == 113
        for model_id in (sunspec.STATUS_MODEL, sunspec.CONTROLS_MODEL, sunspec.MPPT_MODEL):
            assert model_id not in info.models
        assert info.mppt_roles == []
        assert "Modell 122 ist mit 10 Registern kürzer" in caplog.text
        assert "Modell 160 kündigt 2 Module an" in caplog.text

        values = await client.read_inverter_data(info)
        assert values["ac_power"] is not None
        assert "ac_energy_lifetime" not in values
        assert "power_limit" not in values
        assert "pv_power" not in values
    finally:
        await client.close()
        await server.stop()


async def test_short_inverter_model_is_rejected(socket_enabled) -> None:
    """Zu kurzes Wechselrichter-Modell → verständlicher Fehler statt IndexError."""
    server = await _serve(
        sim.device(
            sim.common("Fronius", "Symo GEN24 10.0", "1.36.5-1", "55555555"),
            _truncated(sim.inverter_113(), 40),
        )
    )
    client = FroniusModbusClient("127.0.0.1", server.port)
    try:
        with pytest.raises(FroniusModbusError, match="Kein Wechselrichter-Modell"):
            await client.read_inverter_info(1)
    finally:
        await client.close()
        await server.stop()


def test_min_model_lengths_cover_parsers() -> None:
    """Jeder Parser kommt mit genau der Mindestlänge aus (kein IndexError)."""
    lengths = sunspec.MIN_MODEL_LENGTH
    sunspec.parse_inverter_float([0] * lengths[113])
    sunspec.parse_inverter_int_sf([0] * lengths[103])
    sunspec.parse_meter_float([0] * lengths[213])
    sunspec.parse_meter_int_sf([0] * lengths[203])
    sunspec.parse_nameplate([0] * lengths[sunspec.NAMEPLATE_MODEL])
    sunspec.parse_status([0] * lengths[sunspec.STATUS_MODEL])
    sunspec.parse_controls([0] * lengths[sunspec.CONTROLS_MODEL])
    sunspec.parse_storage([0] * lengths[sunspec.STORAGE_MODEL])
    sunspec.storage_available([0] * lengths[sunspec.STORAGE_MODEL])
    assert sunspec.mppt_complete([0] * lengths[sunspec.MPPT_MODEL])
    # Ein Register weniger darf bei keinem Parser reichen
    for parser, model_id in (
        (sunspec.parse_inverter_float, 113),
        (sunspec.parse_inverter_int_sf, 103),
        (sunspec.parse_meter_float, 213),
        (sunspec.parse_meter_int_sf, 203),
        (sunspec.parse_nameplate, sunspec.NAMEPLATE_MODEL),
        (sunspec.parse_status, sunspec.STATUS_MODEL),
        (sunspec.parse_controls, sunspec.CONTROLS_MODEL),
        (sunspec.parse_storage, sunspec.STORAGE_MODEL),
    ):
        with pytest.raises(IndexError):
            parser([0] * (lengths[model_id] - 1))


async def test_set_power_limit_is_atomic(gen24) -> None:
    """Zwischen Lesen des Skalierungsfaktors und Schreiben läuft keine andere Abfrage."""
    import asyncio

    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        info = await client.read_inverter_info(1)
        order: list[str] = []
        real_read, real_write = client._read_raw, client._write_raw

        async def read_raw(unit: int, address: int, count: int) -> list[int]:
            order.append(f"read {count}")
            await asyncio.sleep(0.05)  # anderen Aufgaben Gelegenheit geben
            return await real_read(unit, address, count)

        async def write_raw(unit: int, address: int, values: list[int]) -> None:
            order.append("write")
            await real_write(unit, address, values)

        client._read_raw = read_raw  # type: ignore[method-assign]
        client._write_raw = write_raw  # type: ignore[method-assign]

        await asyncio.gather(
            client.set_power_limit(info, 40, enabled=True, revert_seconds=300),
            client.read(1, 40000, 2),
        )
        # Skalierungsfaktor (1 Register) und Schreiben direkt hintereinander
        assert order == ["read 1", "write", "read 2"]
        v = await client.read_inverter_data(info)
        assert v["power_limit"] == 40.0 and v["power_limit_active"] is True
    finally:
        await client.close()


async def test_storage_control(gen24) -> None:
    """Modell 124: Leistungsfenster, Mindestreserve und Netzladung schreiben."""
    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        info = await client.read_inverter_info(1)
        start = info.models[sunspec.STORAGE_MODEL][0]
        v = await client.read_inverter_data(info)
        assert v["battery_charge_limit_active"] is False
        assert v["battery_discharge_limit_active"] is False
        assert v["battery_grid_charging_allowed"] is True

        # Nur laden erlauben: Entladegrenze 0 % aktiv (Handbuch, Beispiel 1)
        await client.set_storage_limits(
            info, discharge_limit=0, discharge_active=True, revert_seconds=600
        )
        assert await client.read(1, start + sunspec.STOR_CTL_MOD, 1) == [2]
        # OutWRte, InWRte (unverändert 100 %), WinTms, RvrtTms
        assert await client.read(1, start + sunspec.STOR_OUTWRTE, 4) == [
            0, 10000, 0xFFFF, 600,
        ]
        v = await client.read_inverter_data(info)
        assert v["battery_discharge_limit"] == 0.0
        assert v["battery_discharge_limit_active"] is True
        assert v["battery_control_mode"] == "discharge_limit"

        # Erzwungenes Laden mit mindestens 50 %: Entladegrenze −50 % (Beispiel 7)
        await client.set_storage_limits(info, discharge_limit=-50, revert_seconds=600)
        assert await client.read(1, start + sunspec.STOR_OUTWRTE, 1) == [0x10000 - 5000]
        assert (await client.read_inverter_data(info))["battery_discharge_limit"] == -50.0

        # Beide Grenzen aktiv: −Ladegrenze > Entladegrenze ist ungültig → nichts geschrieben
        with pytest.raises(ValueError, match="kein gültiges Leistungsfenster"):
            await client.set_storage_limits(
                info, charge_limit=40, charge_active=True, revert_seconds=600
            )
        assert await client.read(1, start + sunspec.STOR_CTL_MOD, 1) == [2]
        assert await client.read(1, start + sunspec.STOR_INWRTE, 1) == [10000]

        # Gültig: laden zwischen 50 % und 75 % (Beispiel 5)
        await client.set_storage_limits(
            info, charge_limit=75, charge_active=True, revert_seconds=600
        )
        assert await client.read(1, start + sunspec.STOR_CTL_MOD, 1) == [3]
        assert await client.read(1, start + sunspec.STOR_INWRTE, 1) == [7500]

        # Grenzen wieder aus
        await client.set_storage_limits(
            info, charge_active=False, discharge_active=False, revert_seconds=600
        )
        assert await client.read(1, start + sunspec.STOR_CTL_MOD, 1) == [0]

        with pytest.raises(ValueError, match="außerhalb"):
            await client.set_storage_limits(info, charge_limit=150, revert_seconds=600)

        await client.set_min_reserve(info, 25)
        await client.set_grid_charging(info, False)
        v = await client.read_inverter_data(info)
        assert v["battery_min_reserve"] == 25.0
        assert v["battery_grid_charging_allowed"] is False
        assert v["battery_grid_charging"] == "pv"
    finally:
        await client.close()


async def test_storage_control_requires_storage(socket_enabled) -> None:
    """Ohne Speicher werden Schreibbefehle für Modell 124 abgelehnt."""
    server = sim.FroniusSimulator({1: sim.gen24_float_no_battery()})
    await server.start()
    client = FroniusModbusClient("127.0.0.1", server.port)
    try:
        info = await client.read_inverter_info(1)
        with pytest.raises(FroniusModbusError, match="keinen Speicher"):
            await client.set_min_reserve(info, 20)
    finally:
        await client.close()
        await server.stop()


async def test_hybrid_storage_skips_revert_time(datamanager, caplog) -> None:
    """Symo Hybrid: InOutWRte_RvrtTms ist "Not supported" → nicht schreiben, einmal warnen."""
    client = FroniusModbusClient("127.0.0.1", datamanager.port)
    try:
        info = await client.read_inverter_info(1)
        assert info.hybrid_storage
        start = info.models[sunspec.STORAGE_MODEL][0]
        before = await client.read(1, start + sunspec.STOR_RVRTTMS, 1)

        await client.set_storage_limits(
            info, discharge_limit=0, discharge_active=True, revert_seconds=600
        )
        await client.set_storage_limits(info, discharge_limit=10, revert_seconds=600)
        assert await client.read(1, start + sunspec.STOR_CTL_MOD, 1) == [2]
        assert await client.read(1, start + sunspec.STOR_OUTWRTE, 1) == [1000]
        assert await client.read(1, start + sunspec.STOR_RVRTTMS, 1) == before
        assert caplog.text.count("Rückfallzeit für Lade-/Entladegrenzen") == 1
    finally:
        await client.close()


async def test_detect_meter_retries_after_timeout(gen24) -> None:
    """Erste Abfrage ohne Antwort (z. B. direkt nach der Wechselrichter-Abfrage):
    zweiter Versuch findet den Zähler. Gateway-Fehler werden wiederholt,
    "Adresse gibt es nicht" nicht."""
    from unittest.mock import patch

    from custom_components.fronius_modbus_tcp.api import FroniusConnectionError

    original = FroniusModbusClient.read_meter_info
    calls: list[int] = []

    async def flaky(self, unit):
        calls.append(unit)
        if len(calls) == 1:
            raise FroniusConnectionError("keine Antwort")
        return await original(self, unit)

    with patch.object(FroniusModbusClient, "read_meter_info", flaky):
        meter = await async_detect_meter("127.0.0.1", gen24.port, [200])
    assert meter is not None and meter.unit_id == 200
    assert calls == [200, 200]

    # Gateway-Fehler 11 (Zähler antwortet nicht, Simulator: Unit fehlt): ein
    # zweiter Versuch, danach aufgeben
    calls.clear()
    with patch.object(FroniusModbusClient, "read_meter_info", lambda self, unit: (
        calls.append(unit), original(self, unit))[1]):
        assert await async_detect_meter("127.0.0.1", gen24.port, [201]) is None
    assert calls == [201, 201]

    # "Adresse gibt es nicht" (Code 2) ist eindeutig: kein zweiter Versuch
    calls.clear()

    async def illegal_address(self, unit):
        calls.append(unit)
        raise FroniusModbusError("Illegal Data Address", 2)

    with patch.object(FroniusModbusClient, "read_meter_info", illegal_address):
        assert await async_detect_meter("127.0.0.1", gen24.port, [201]) is None
    assert calls == [201]


@pytest.mark.parametrize(
    ("mode", "percent", "window"),
    [
        ("auto", 0, (100.0, 100.0, False, False)),
        ("charge_only", 0, (100.0, 0.0, False, True)),  # Handbuch Beispiel 1
        ("discharge_only", 0, (0.0, 100.0, True, False)),  # Beispiel 2
        ("hold", 0, (0.0, 0.0, True, True)),  # Beispiel 3
        ("forced_charge", 25, (25, -25, True, True)),
        ("forced_discharge", 50, (-50, 50, True, True)),  # Beispiel 6
    ],
)
def test_storage_mode_roundtrip(mode, percent, window) -> None:
    """Jeder Modus ergibt ein gültiges Fenster und wird beim Lesen wiedererkannt."""
    result = sunspec.storage_mode_window(mode, percent)
    assert result == window
    charge, discharge, charge_on, discharge_on = result
    bits = (sunspec.STOR_BIT_CHARGE if charge_on else 0) | (
        sunspec.STOR_BIT_DISCHARGE if discharge_on else 0
    )
    sunspec.check_storage_window(bits, charge, discharge)
    assert sunspec.detect_storage_mode(charge_on, discharge_on, charge, discharge) == mode


def test_storage_mode_detection_edge_cases() -> None:
    detect = sunspec.detect_storage_mode
    assert detect(None, False, 100, 100) is None
    # Zwangsmodus mit 0 W ist "Halten"
    assert detect(True, True, 0.0, -0.0) == "hold"
    # Rundung der 2 Nachkommastellen wird toleriert
    assert detect(True, True, 33.33, -33.34) == "forced_charge"
    # alles andere: eigene Grenzen
    assert detect(True, True, 50, 50) == "custom"
    assert detect(False, True, 100, -50) == "custom"  # Beispiel 7
    assert detect(True, False, 30, 100) == "custom"
    with pytest.raises(ValueError):
        sunspec.storage_mode_window("custom")
    with pytest.raises(ValueError):
        sunspec.storage_mode_window("forced_charge", 120)
    assert sunspec.watts_to_percent(2500, 10000) == 25.0
    with pytest.raises(ValueError):
        sunspec.watts_to_percent(100, 0)


async def test_connection_dropped_after_timeout(gen24) -> None:
    """Keine Antwort: Verbindung trennen, damit eine verspätete Antwort nicht bei
    der nächsten Anfrage landet; die nächste Abfrage verbindet neu."""
    import asyncio
    from unittest.mock import patch

    from pymodbus.exceptions import ModbusIOException

    from custom_components.fronius_modbus_tcp.api import FroniusConnectionError

    client = FroniusModbusClient("127.0.0.1", gen24.port)
    try:
        assert await client.read(1, 40000, 2)
        assert client._client.connected

        async def no_response(*args, **kwargs):
            raise ModbusIOException("No response received after 1 retries")

        with (
            patch.object(client._client, "read_holding_registers", no_response),
            pytest.raises(FroniusConnectionError),
        ):
            await client.read(1, 40000, 2)
        assert not client._client.connected

        # Nächste Abfrage baut die Verbindung neu auf
        assert sim.s("SunS", 2) == await client.read(1, 40000, 2)
        assert client._client.connected

        # Abbruch (Entladen) ist kein Verbindungsfehler: Verbindung bleibt
        async def cancelled(*args, **kwargs):
            err = ModbusIOException("Request cancelled outside pymodbus")
            err.__cause__ = asyncio.CancelledError()
            raise err

        with (
            patch.object(client._client, "read_holding_registers", cancelled),
            pytest.raises(asyncio.CancelledError),
        ):
            await client.read(1, 40000, 2)
        assert client._client.connected
    finally:
        await client.close()
