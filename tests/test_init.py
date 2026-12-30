"""End-to-End-Tests: Einrichtungsdialog und Setup in Home Assistant."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.fronius_modbus_tcp.const import (
    CONF_ALLOW_CONTROL,
    CONF_EXTRA_METER_UNIT_IDS,
    CONF_METER_SEARCH,
    CONF_METER_UNIT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SITE_REGISTERS,
    CONF_UNIT_ID,
    DOMAIN,
)

from . import simulator as sim


@pytest.fixture
async def gen24(socket_enabled):
    server = sim.FroniusSimulator({1: sim.gen24_plus_float(), 200: sim.meter_213()})
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
async def gen24_plain(socket_enabled):
    server = sim.FroniusSimulator({1: sim.gen24_float_no_battery()})
    await server.start()
    yield server
    await server.stop()


async def _setup(hass: HomeAssistant, port: int, **extra) -> config_entries.ConfigEntry:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_UNIT_ID: 1, **extra},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"]


def _find_device(dev_reg: dr.DeviceRegistry, entry, identifier: str):
    """Gerät eines Eintrags über seine Kennung (unabhängig von der HA-Version)."""
    (device,) = [
        d
        for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
        if (DOMAIN, identifier) in d.identifiers
    ]
    return device


def _state(hass: HomeAssistant, entity_registry, unique_id: str):
    entity_id = entity_registry.async_get_entity_id("sensor", DOMAIN, unique_id)
    assert entity_id, unique_id
    return hass.states.get(entity_id)


async def test_gen24_plus_with_meter(hass: HomeAssistant, gen24) -> None:
    entry = await _setup(hass, gen24.port)
    assert entry.title == "Fronius Symo GEN24 10.0 Plus"
    assert entry.unique_id == "33333333"
    assert entry.data[CONF_METER_UNIT_ID] == 200  # automatisch gefunden
    assert entry.data[CONF_SITE_REGISTERS] is False  # GEN24, dauerhaft gemerkt

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    s = lambda uid: _state(hass, ent_reg, uid)  # noqa: E731

    assert float(s("33333333_ac_power").state) == 3333.3
    assert float(s("33333333_pv_power").state) == 3270
    assert float(s("33333333_pv_current").state) == 8.1
    # Mehrere DC-Eingänge: DCA/DCV vom Gerät nicht unterstützt → keine Sensoren
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_dc_current") is None
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_dc_voltage") is None
    assert float(s("33333333_dc_power").state) == 3400.0

    # Modell 120: Nennleistung und Batteriekapazität
    assert float(s("33333333_rated_power").state) == 10000
    assert float(s("33333333_battery_capacity").state) == pytest.approx(10.24)

    # Modell 123: aktive Drosselung als Sensor und Binärsensoren
    assert float(s("33333333_power_limit").state) == 70.0
    limit_active = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, "33333333_power_limit_active"
    )
    feed_in = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, "33333333_feed_in_enabled")
    assert hass.states.get(limit_active).state == "on"

    # Modell 122: genaue Gesamtenergie (kWh) und Isolationswiderstand
    assert float(s("33333333_ac_energy_lifetime").state) == pytest.approx(12345.679)
    assert float(s("33333333_isolation_resistance").state) == 1_500_000

    # Evt1 im Klartext
    assert s("33333333_event_message").state == "Over temperature; AC voltage above limit"

    # EvtVnd1 (GEN24): Warnung aktiv, kein Fehler
    warning = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, "33333333_warning_active")
    error = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, "33333333_error_active")
    assert hass.states.get(warning).state == "on"
    assert hass.states.get(error).state == "off"
    assert hass.states.get(feed_in).state == "on"
    assert float(s("33333333_mppt_1_dc_power").state) == 1680
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_mppt_3_dc_power") is None
    assert float(s("33333333_battery_power").state) == 1440
    assert float(s("33333333_battery_soc").state) == 54.2
    assert s("33333333_battery_state").state == "charging"
    # Energie wird in kWh angezeigt
    assert float(s("33333333_battery_charge_energy").state) == pytest.approx(111.111)

    meter_power = s("meter_M0000001_meter_power")
    assert float(meter_power.state) == -1500.0
    assert float(s("meter_M0000001_meter_energy_import").state) == pytest.approx(3000.0)

    inverter_dev = _find_device(dev_reg, entry, "33333333")
    meter_dev = _find_device(dev_reg, entry, "meter_M0000001")
    assert inverter_dev and meter_dev
    assert meter_dev.via_device_id == inverter_dev.id
    assert meter_dev.name == "Smart Meter TS 65A-3"

    # Gerät darf nicht doppelt eingerichtet werden
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: gen24.port, CONF_UNIT_ID: 1}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_meter_disabled(hass: HomeAssistant, gen24) -> None:
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    assert entry.data[CONF_METER_UNIT_ID] is None
    # 0 = ausdrücklich kein Zähler: im Betrieb wird nicht gesucht
    assert entry.data[CONF_METER_SEARCH] is False
    ent_reg = er.async_get(hass)
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "meter_M0000001_meter_power") is None
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_meter_not_found(hass: HomeAssistant, gen24) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: gen24.port, CONF_UNIT_ID: 1, CONF_METER_UNIT_ID: 201},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_METER_UNIT_ID: "meter_not_found"}


async def test_meter_found_later(hass: HomeAssistant, gen24, caplog) -> None:
    """Zähler antwortet beim Start nicht → spätere Suche findet ihn, Entitäten erscheinen."""
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.fronius_modbus_tcp.api import (
        FroniusModbusClient,
        FroniusModbusError,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="33333333",
        data={
            CONF_HOST: "127.0.0.1",
            CONF_PORT: gen24.port,
            CONF_UNIT_ID: 1,
            CONF_METER_UNIT_ID: 200,
        },
    )
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    uid = "meter_M0000001_meter_power"

    with patch.object(
        FroniusModbusClient,
        "read_meter_info",
        side_effect=FroniusModbusError("keine Antwort"),
    ) as probe:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert "Die Suche wird alle 5 Minuten wiederholt" in caplog.text
        assert not ent_reg.async_get_entity_id("sensor", DOMAIN, uid)
        coordinator = entry.runtime_data

        # Vor Ablauf des Intervalls wird nicht erneut gesucht
        await coordinator.async_refresh()
        assert probe.call_count == 1

        # Intervall abgelaufen: erste Wiederholung erfolglos
        coordinator._meter_next_retry = dt_util.utcnow()
        await coordinator.async_refresh()
        assert probe.call_count == 2
        assert not ent_reg.async_get_entity_id("sensor", DOMAIN, uid)

    # Zähler antwortet wieder → Eintrag lädt neu, Zähler-Entitäten erscheinen
    coordinator._meter_next_retry = dt_util.utcnow()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert "Eintrag wird neu geladen" in caplog.text
    state = _state(hass, ent_reg, uid)
    assert state is not None and state.state not in ("unknown", "unavailable")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_meter_search_after_setup(
    hass: HomeAssistant, gen24_plain, caplog
) -> None:
    """Feld leer, Suche bei der Einrichtung erfolglos → Hinweis im Log, die
    Integration sucht im Betrieb weiter und trägt den Zähler fest ein."""
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, gen24_plain.port)
    assert entry.data[CONF_METER_UNIT_ID] is None
    assert entry.data[CONF_METER_SEARCH] is True
    assert "automatische Suche hat keinen Smart Meter gefunden" in caplog.text
    ent_reg = er.async_get(hass)
    uid = "meter_M0000001_meter_power"
    assert not ent_reg.async_get_entity_id("sensor", DOMAIN, uid)

    # Reconfigure schlägt weiter das leere Feld (automatische Suche) vor, nicht 0
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    fields = {str(key): key for key in result["data_schema"].schema}
    assert fields[CONF_METER_UNIT_ID].description.get("suggested_value") is None
    hass.config_entries.flow.async_abort(result["flow_id"])

    # Zähler antwortet jetzt (z. B. war er beim Einrichten kurz nicht erreichbar)
    gen24_plain.units[200] = sim.build_registers({200: sim.meter_213()})[200]
    coordinator = entry.runtime_data
    coordinator._meter_next_search = dt_util.utcnow()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert entry.data[CONF_METER_UNIT_ID] == 200
    assert entry.data[CONF_METER_SEARCH] is False
    state = _state(hass, ent_reg, uid)
    assert state is not None and state.state not in ("unknown", "unavailable")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_gen24_without_battery(hass: HomeAssistant, gen24_plain) -> None:
    entry = await _setup(hass, gen24_plain.port)
    assert entry.data[CONF_METER_UNIT_ID] is None
    ent_reg = er.async_get(hass)
    uids = {
        e.unique_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }
    assert "55555555_pv_power" in uids
    assert not any("battery" in uid for uid in uids)
    # Einphasig: keine Sensoren für L2/L3
    assert "55555555_ac_voltage_bn" not in uids
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_cannot_connect(hass: HomeAssistant, socket_enabled) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: sim.free_port(), CONF_UNIT_ID: 1},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_second_inverter_same_host_gets_no_meter(hass: HomeAssistant, socket_enabled) -> None:
    """Datamanager mit zwei Wechselrichtern: Zähler nur beim ersten Eintrag."""
    server = sim.FroniusSimulator(
        {1: sim.datamanager_hybrid_int(), 2: sim.gen24_float_no_battery(), 240: sim.meter_203()}
    )
    await server.start()
    try:
        first = await _setup(hass, server.port)
        assert first.data[CONF_METER_UNIT_ID] == 240
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "127.0.0.1", CONF_PORT: server.port, CONF_UNIT_ID: 2},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["result"].data[CONF_METER_UNIT_ID] is None
        assert result["result"].data[CONF_METER_SEARCH] is False
        await hass.async_block_till_done()
        for entry in hass.config_entries.async_entries(DOMAIN):
            assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_setup_errors_are_logged(hass: HomeAssistant, gen24, caplog) -> None:
    """Fehler beim Einrichten landen mit Host, Port, Unit-ID und Ursache im Log."""
    caplog.set_level("INFO", logger="custom_components.fronius_modbus_tcp")

    # Falsche Unit-ID: Gerät antwortet, liefert aber keine Wechselrichterdaten
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: gen24.port, CONF_UNIT_ID: 7, CONF_METER_UNIT_ID: 0},
    )
    assert result["errors"] == {"base": "not_sunspec"}
    assert f"127.0.0.1:{gen24.port} (Unit-ID 7)" in caplog.text
    assert "keine SunSpec-Wechselrichterdaten" in caplog.text

    # Smart Meter unter angegebener Adresse nicht vorhanden
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: gen24.port, CONF_UNIT_ID: 1, CONF_METER_UNIT_ID: 201},
    )
    assert result["errors"] == {CONF_METER_UNIT_ID: "meter_not_found"}
    assert "kein Smart Meter unter Unit-ID 201" in caplog.text
    assert "Symo GEN24 10.0 Plus erkannt" in caplog.text

    # Keine Verbindung
    port = sim.free_port()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_UNIT_ID: 1}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    assert f"127.0.0.1:{port} (Unit-ID 1): keine Verbindung" in caplog.text


async def test_single_dc_input_keeps_dc_sensors(hass: HomeAssistant, socket_enabled) -> None:
    """Nur ein DC-Eingang: DC-Strom und DC-Spannung kommen aus dem Inverter-Model."""
    server = sim.FroniusSimulator({1: sim.single_mppt_float()})
    await server.start()
    try:
        entry = await _setup(hass, server.port, **{CONF_METER_UNIT_ID: 0})
        ent_reg = er.async_get(hass)
        assert float(_state(hass, ent_reg, "66666666_dc_current").state) == 8.2
        assert float(_state(hass, ent_reg, "66666666_dc_voltage").state) == 410.0
        assert float(_state(hass, ent_reg, "66666666_pv_current").state) == 8.2
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_unsupported_sensors_not_created(hass: HomeAssistant, gen24) -> None:
    """Vom Gerät als "nicht unterstützt" gemeldete Werte → kein Sensor, alte Einträge weg."""
    ent_reg = er.async_get(hass)
    # Eintrag aus einer älteren Version vorhanden
    stale = ent_reg.async_get_or_create(
        "sensor", DOMAIN, "33333333_temperature_heatsink"
    )

    entry = await _setup(hass, gen24.port)
    uids = {
        e.unique_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }
    # Simulator: TmpCab = 41 °C, TmpSnk/TmpTrns/TmpOt = NaN
    assert "33333333_temperature_cabinet" in uids
    assert "33333333_temperature_heatsink" not in uids
    assert "33333333_temperature_transformer" not in uids
    assert "33333333_temperature_other" not in uids
    assert ent_reg.async_get(stale.entity_id) is None
    # Unterstützte optionale Werte bleiben
    assert "33333333_mppt_1_dc_energy" in uids
    assert "meter_M0000001_meter_energy_import_a" in uids
    # Kernwerte sind nie betroffen
    assert "33333333_ac_power" in uids

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_known_sensor_survives_missing_value(
    hass: HomeAssistant, gen24, socket_enabled
) -> None:
    """Früher gelieferter Wert fehlt beim Neustart → Sensor und Einstellungen bleiben."""
    import struct

    ent_reg = er.async_get(hass)
    entry = await _setup(hass, gen24.port)
    uid = "33333333_temperature_cabinet"
    entity_id = ent_reg.async_get_entity_id("sensor", DOMAIN, uid)
    assert entity_id
    ent_reg.async_update_entity(entity_id, name="Schaltschrank")
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    # Gleiches Gerät, TmpCab jetzt NaN (z. B. nachts)
    regs = sim.gen24_plus_float()
    hi, lo = struct.unpack(">HH", struct.pack(">f", 41.0))
    nan = list(struct.unpack(">HH", struct.pack(">f", sim.NAN)))
    (pos,) = [i for i in range(len(regs) - 1) if regs[i : i + 2] == [hi, lo]]
    regs[pos : pos + 2] = nan
    server = sim.FroniusSimulator({1: regs, 200: sim.meter_213()})
    await server.start()
    try:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_PORT: server.port}
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert ent_reg.async_get_entity_id("sensor", DOMAIN, uid) == entity_id
        assert ent_reg.async_get(entity_id).name == "Schaltschrank"
        # Nie gelieferte Werte werden weiterhin nicht angelegt
        assert not ent_reg.async_get_entity_id(
            "sensor", DOMAIN, "33333333_temperature_heatsink"
        )
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_hybrid_unused_energy_not_created(hass: HomeAssistant, socket_enabled) -> None:
    """Symo Hybrid: DCWH nicht unterstützt (0) → kein Energiesensor für den String."""
    server = sim.FroniusSimulator({1: sim.datamanager_hybrid_int()})
    await server.start()
    try:
        entry = await _setup(hass, server.port, **{CONF_METER_UNIT_ID: 0})
        ent_reg = er.async_get(hass)
        uids = {
            e.unique_id
            for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
        }
        assert "44444444_mppt_1_dc_power" in uids
        assert "44444444_mppt_1_dc_energy" not in uids
        # Ohne Fronius-Register keine Anlagensummen
        assert "44444444_site_energy_day" not in uids
        # Nennwerte: WRtg vorhanden, ARtg und Batteriekapazität nicht unterstützt
        assert "44444444_rated_power" in uids
        # Modell 122 nicht unterstützt → keine Sensoren
        assert "44444444_ac_energy_lifetime" not in uids
        assert "44444444_isolation_resistance" not in uids
        assert "44444444_rated_current" not in uids
        assert "44444444_battery_capacity" not in uids
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_datamanager_site_totals(hass: HomeAssistant, socket_enabled) -> None:
    """Datamanager: Anlagenleistung und Tages-/Jahres-/Gesamtenergie als Sensoren."""
    server = sim.FroniusSimulator(
        {
            1: (
                sim.datamanager_hybrid_int(evt_vnd=(0x20, 0x4, 0, 0)),
                sim.fronius_registers(day=12_345, state_code=306),
            )
        }
    )
    await server.start()
    try:
        entry = await _setup(hass, server.port, **{CONF_METER_UNIT_ID: 0})
        ent_reg = er.async_get(hass)
        s = lambda uid: _state(hass, ent_reg, uid)  # noqa: E731
        assert float(s("44444444_site_power").state) == 2000
        assert float(s("44444444_site_energy_day").state) == pytest.approx(12.345)
        assert float(s("44444444_site_energy_year").state) == pytest.approx(1234.567)
        assert float(s("44444444_site_energy_total").state) == pytest.approx(9330.29)
        # Symo Hybrid → Symo-Tabelle
        assert s("44444444_state_code").state == "306"
        assert s("44444444_state_message").state == "Power Low"
        # Fehlerklassen aus EvtVnd1-4 (Symo-Tabelle)
        assert s("44444444_vendor_events").state == "Power low; 24h no feed in"
        error = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, "44444444_error_active")
        assert hass.states.get(error).state == "on"
        # Warnungen gibt es nur beim GEN24
        assert ent_reg.async_get_entity_id(
            "binary_sensor", DOMAIN, "44444444_warning_active"
        ) is None
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


# --- Steuerung (Option "Steuerung erlauben") -----------------------------------


async def _enable_control(hass: HomeAssistant, entry) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_ALLOW_CONTROL: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_control_disabled_by_default(hass: HomeAssistant, gen24) -> None:
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    ent_reg = er.async_get(hass)
    domains = {e.domain for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}
    assert domains == {"sensor", "binary_sensor"}
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_control_entities(hass: HomeAssistant, gen24) -> None:
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    ent_reg = er.async_get(hass)
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_power_limit")

    await _enable_control(hass, entry)
    eid = lambda domain, key: ent_reg.async_get_entity_id(domain, DOMAIN, f"33333333_{key}")  # noqa: E731

    # Anzeige-Entitäten durch schaltbare ersetzt
    assert eid("sensor", "power_limit") is None
    assert eid("binary_sensor", "power_limit_active") is None
    assert eid("binary_sensor", "feed_in_enabled") is None
    number, revert = eid("number", "power_limit"), eid("number", "revert_time")
    limit_switch, feed_in = eid("switch", "power_limit_active"), eid("switch", "feed_in_enabled")
    assert hass.states.get(number).state == "70.0"
    assert hass.states.get(limit_switch).state == "on"
    assert hass.states.get(feed_in).state == "on"
    assert hass.states.get(revert).state == "300"
    # GEN24: kein Button "Ereignisse zurücksetzen"
    assert eid("button", "reset_events") is None

    # Rückfallzeit ändern, dann Leistungsbegrenzung auf 40 %
    await hass.services.async_call(
        "number", "set_value", {"entity_id": revert, "value": 900}, blocking=True
    )
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": 40}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(number).state == "40.0"
    coordinator = entry.runtime_data
    start = coordinator.inverter.models[123][0]
    assert await coordinator.client.read(1, start + 3, 5) == [4000, 0, 900, 0, 1]

    # Begrenzung aus, Standby ein
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": limit_switch}, blocking=True
    )
    await hass.services.async_call("switch", "turn_off", {"entity_id": feed_in}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(limit_switch).state == "off"
    assert hass.states.get(feed_in).state == "off"
    assert await coordinator.client.read(1, start, 3) == [0, 900, 0]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_reset_events_button(hass: HomeAssistant, socket_enabled) -> None:
    server = sim.FroniusSimulator(
        {1: (sim.datamanager_hybrid_int(), sim.fronius_registers(state_code=306))}
    )
    await server.start()
    try:
        entry = await _setup(hass, server.port, **{CONF_METER_UNIT_ID: 0})
        await _enable_control(hass, entry)
        ent_reg = er.async_get(hass)
        button = ent_reg.async_get_entity_id("button", DOMAIN, "44444444_reset_events")
        assert button
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
        assert await entry.runtime_data.client.read(1, 214, 1) == [0xFFFF]
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_power_low_is_no_error(hass: HomeAssistant, socket_enabled) -> None:
    """Datamanager am Abend: State Code 306 "Power Low" löst keinen Fehler aus."""
    server = sim.FroniusSimulator(
        {
            1: (
                sim.datamanager_hybrid_int(evt_vnd=(0x20, 0, 0, 0)),
                sim.fronius_registers(state_code=306),
            )
        }
    )
    await server.start()
    try:
        entry = await _setup(hass, server.port, **{CONF_METER_UNIT_ID: 0})
        ent_reg = er.async_get(hass)
        s = lambda uid: _state(hass, ent_reg, uid)  # noqa: E731
        assert s("44444444_state_message").state == "Power Low"
        assert s("44444444_vendor_events").state == "Power low"
        error = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, "44444444_error_active")
        assert hass.states.get(error).state == "off"
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_site_registers_stored_for_old_entry(
    hass: HomeAssistant, socket_enabled
) -> None:
    """Eintrag ohne gespeicherten Gerätetyp: Ergebnis nachtragen, danach nicht mehr prüfen."""
    from unittest.mock import patch

    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.fronius_modbus_tcp.api import (
        FroniusModbusClient,
        FroniusModbusError,
    )

    server = sim.FroniusSimulator(
        {1: (sim.datamanager_hybrid_int(), sim.fronius_registers())}
    )
    await server.start()
    try:
        entry = MockConfigEntry(
            domain=DOMAIN,
            unique_id="44444444",
            data={
                CONF_HOST: "127.0.0.1",
                CONF_PORT: server.port,
                CONF_UNIT_ID: 1,
                CONF_METER_UNIT_ID: None,
            },
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.data[CONF_SITE_REGISTERS] is True
        ent_reg = er.async_get(hass)
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, "44444444_site_power")

        # Neustart: Probe würde fehlschlagen, wird aber nicht mehr ausgeführt
        with patch.object(
            FroniusModbusClient,
            "_probe_site_registers",
            side_effect=FroniusModbusError("darf nicht aufgerufen werden"),
        ) as probe:
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert probe.call_count == 0
        assert entry.runtime_data.inverter.has_site_registers
        assert _state(hass, ent_reg, "44444444_site_power") is not None

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_entries_on_same_host_share_connection(
    hass: HomeAssistant, socket_enabled
) -> None:
    """Zwei Wechselrichter am selben Datamanager teilen sich Client und Verbindung."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.fronius_modbus_tcp.client_pool import _pool

    def _device(serial: str) -> tuple[list[int], dict[int, int]]:
        regs = sim.datamanager_hybrid_int()
        old = sim.s("44444444", 16)
        (pos,) = [i for i in range(len(regs) - 15) if regs[i : i + 16] == old]
        regs[pos : pos + 16] = sim.s(serial, 16)
        return regs, sim.fronius_registers()

    server = sim.FroniusSimulator({1: _device("44444444"), 2: _device("55555555")})
    other = sim.FroniusSimulator({1: sim.gen24_float_no_battery()})
    await server.start()
    await other.start()
    try:
        entries = []
        for unit, serial, port in (
            (1, "44444444", server.port),
            (2, "55555555", server.port),
            (1, "other", other.port),
        ):
            entry = MockConfigEntry(
                domain=DOMAIN,
                unique_id=serial,
                data={
                    CONF_HOST: "127.0.0.1",
                    CONF_PORT: port,
                    CONF_UNIT_ID: unit,
                    CONF_METER_UNIT_ID: None,
                },
            )
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            entries.append(entry)
        await hass.async_block_till_done()
        first, second, third = entries

        client = first.runtime_data.client
        assert second.runtime_data.client is client
        assert third.runtime_data.client is not client  # anderes Gerät
        assert len(_pool(hass)) == 2

        # Ein Eintrag wird entladen: Verbindung bleibt für den anderen bestehen
        assert await hass.config_entries.async_unload(first.entry_id)
        await hass.async_block_till_done()
        assert client._client.connected
        await second.runtime_data.async_refresh()
        assert second.runtime_data.last_update_success

        # Letzter Nutzer weg → Verbindung geschlossen, Pool leer
        assert await hass.config_entries.async_unload(second.entry_id)
        assert await hass.config_entries.async_unload(third.entry_id)
        await hass.async_block_till_done()
        assert not client._client.connected
        assert _pool(hass) == {}
    finally:
        await server.stop()
        await other.stop()


async def test_reconfigure(hass: HomeAssistant, gen24, gen24_plain) -> None:
    """Verbindungsdaten ändern: gleiches Gerät an neuer Adresse, falsches Gerät, kein Gerät."""
    entry = await _setup(hass, gen24.port)
    assert entry.data[CONF_METER_UNIT_ID] == 200
    ent_reg = er.async_get(hass)
    entity_id = ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_ac_power")

    async def _reconfigure(port: int, **extra):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_RECONFIGURE,
                "entry_id": entry.entry_id,
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reconfigure"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_UNIT_ID: 1, **extra},
        )
        await hass.async_block_till_done()
        return result

    # Anderes Gerät (andere Seriennummer) unter der neuen Adresse → abgelehnt
    result = await _reconfigure(gen24_plain.port, **{CONF_METER_UNIT_ID: 0})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_PORT] == gen24.port

    # Nichts erreichbar → Formular mit Fehler, Eintrag unverändert
    result = await _reconfigure(1, **{CONF_METER_UNIT_ID: 0})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data[CONF_PORT] == gen24.port

    old_client = entry.runtime_data.client
    # Gleiches Gerät an neuer Adresse, Zähler abgewählt
    moved = sim.FroniusSimulator({1: sim.gen24_plus_float(), 200: sim.meter_213()})
    await moved.start()
    try:
        result = await _reconfigure(moved.port, **{CONF_METER_UNIT_ID: 0})
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_PORT] == moved.port
        assert entry.data[CONF_METER_UNIT_ID] is None
        # Die Verbindung zur alten Adresse ist freigegeben und geschlossen
        from custom_components.fronius_modbus_tcp.client_pool import _pool

        assert list(_pool(hass)) == [("127.0.0.1", moved.port)]
        assert old_client is not entry.runtime_data.client
        assert not old_client._client.connected
        with pytest.raises(Exception, match="geschlossen"):
            await old_client.read(1, 40000, 2)
        assert entry.data[CONF_SITE_REGISTERS] is False
        assert entry.unique_id == "33333333"
        # Entität bleibt dieselbe und liefert wieder Werte
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_ac_power") == entity_id
        assert hass.states.get(entity_id).state not in ("unknown", "unavailable")
        assert entry.runtime_data.meter is None

        # Zählerfeld leer → automatische Suche findet ihn wieder
        result = await _reconfigure(moved.port)
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_METER_UNIT_ID] == 200
        assert entry.runtime_data.meter is not None

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await moved.stop()


async def test_storage_control_entities(hass: HomeAssistant, gen24, gen24_plain) -> None:
    """Speichersteuerung: Entitäten ersetzen die Anzeige-Sensoren und schreiben ins Gerät."""
    from homeassistant.exceptions import HomeAssistantError

    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    ent_reg = er.async_get(hass)
    eid = lambda domain, key: ent_reg.async_get_entity_id(domain, DOMAIN, f"33333333_{key}")  # noqa: E731
    assert eid("sensor", "battery_min_reserve")
    assert eid("number", "battery_min_reserve") is None

    await _enable_control(hass, entry)
    for key in (
        "battery_charge_limit",
        "battery_discharge_limit",
        "battery_min_reserve",
        "battery_grid_charging",
    ):
        assert eid("sensor", key) is None, key
    # Status und Steuermodus bleiben als Sensoren
    assert eid("sensor", "battery_soc")
    charge = eid("number", "battery_charge_limit")
    discharge = eid("number", "battery_discharge_limit")
    reserve = eid("number", "battery_min_reserve")
    discharge_on = eid("switch", "battery_discharge_limit_active")
    charge_on = eid("switch", "battery_charge_limit_active")
    grid = eid("switch", "battery_grid_charging_allowed")
    assert hass.states.get(charge).state == "100.0"
    assert hass.states.get(reserve).state == "10.0"
    assert hass.states.get(discharge_on).state == "off"
    assert hass.states.get(grid).state == "on"

    async def call(domain: str, service: str, entity_id: str, **data) -> None:
        await hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await hass.async_block_till_done()

    await call("number", "set_value", discharge, value=-50)
    await call("switch", "turn_on", discharge_on)
    await call("number", "set_value", reserve, value=30)
    await call("switch", "turn_off", grid)
    assert hass.states.get(discharge).state == "-50.0"
    assert hass.states.get(discharge_on).state == "on"
    assert hass.states.get(reserve).state == "30.0"
    assert hass.states.get(grid).state == "off"

    coordinator = entry.runtime_data
    start = coordinator.inverter.models[124][0]
    regs = await coordinator.client.read(1, start, 24)
    assert regs[3] == 2 and regs[5] == 3000 and regs[10] == 0x10000 - 5000
    assert regs[13] == 300 and regs[15] == 0

    # Ungültiges Fenster → verständlicher Fehler, Gerät unverändert
    await call("number", "set_value", charge, value=20)
    with pytest.raises(HomeAssistantError):
        await call("switch", "turn_on", charge_on)
    assert (await coordinator.client.read(1, start + 3, 1)) == [2]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    # Ohne Speicher keine Speicher-Entitäten
    plain = await _setup(hass, gen24_plain.port)
    await _enable_control(hass, plain)
    assert not [
        e
        for e in er.async_entries_for_config_entry(ent_reg, plain.entry_id)
        if "battery" in e.unique_id
    ]
    assert await hass.config_entries.async_unload(plain.entry_id)
    await hass.async_block_till_done()


async def test_battery_mode_select(hass: HomeAssistant, gen24) -> None:
    """Speichermodus setzt fertige Fenster; Zwangsleistung und Grenzen auch in W."""
    from homeassistant.exceptions import ServiceValidationError

    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    await _enable_control(hass, entry)
    ent_reg = er.async_get(hass)
    eid = lambda domain, key: ent_reg.async_get_entity_id(domain, DOMAIN, f"33333333_{key}")  # noqa: E731
    mode = eid("select", "battery_mode")
    forced = eid("number", "battery_forced_power")
    charge_w = eid("number", "battery_charge_limit_power")
    discharge_w = eid("number", "battery_discharge_limit_power")
    assert hass.states.get(mode).state == "auto"
    # ohne Vorgabe: halbe Nennleistung (WChaMax 10 000 W im Simulator)
    assert hass.states.get(forced).state == "5000"
    assert hass.states.get(charge_w).state == "10000"
    assert hass.states.get(charge_w).attributes["min"] == -10000

    coordinator = entry.runtime_data
    start = coordinator.inverter.models[124][0]

    async def call(domain: str, service: str, entity_id: str, **data) -> None:
        await hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await hass.async_block_till_done()

    async def regs() -> list[int]:
        return await coordinator.client.read(1, start, 24)

    def s16(value: int) -> int:
        return value - 0x10000 if value & 0x8000 else value

    await call("select", "select_option", mode, option="charge_only")
    r = await regs()
    assert (r[3], s16(r[10]), s16(r[11])) == (2, 0, 10000)
    assert hass.states.get(mode).state == "charge_only"

    await call("select", "select_option", mode, option="hold")
    r = await regs()
    assert (r[3], s16(r[10]), s16(r[11])) == (3, 0, 0)

    # Zwangsladen mit 2 500 W = 25 % → Ladegrenze 25 %, Entladegrenze −25 %
    await call("number", "set_value", forced, value=2500)
    await call("select", "select_option", mode, option="forced_charge")
    r = await regs()
    assert (r[3], s16(r[10]), s16(r[11])) == (3, -2500, 2500)
    assert hass.states.get(mode).state == "forced_charge"
    assert hass.states.get(discharge_w).state == "-2500"

    # neue Zwangsleistung wirkt im laufenden Zwangsmodus sofort
    await call("number", "set_value", forced, value=4000)
    r = await regs()
    assert (s16(r[10]), s16(r[11])) == (-4000, 4000)

    await call("select", "select_option", mode, option="forced_discharge")
    r = await regs()
    assert (r[3], s16(r[10]), s16(r[11])) == (3, 4000, -4000)

    # Grenze in W einstellen → eigene Grenzen
    await call("number", "set_value", charge_w, value=1500)
    r = await regs()
    assert s16(r[11]) == 1500
    assert hass.states.get(mode).state == "custom"
    with pytest.raises(ServiceValidationError):
        await call("select", "select_option", mode, option="custom")

    await call("select", "select_option", mode, option="auto")
    r = await regs()
    assert (r[3], s16(r[10]), s16(r[11])) == (0, 10000, 10000)
    assert hass.states.get(mode).state == "auto"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_active_controls_are_renewed(hass: HomeAssistant, gen24) -> None:
    """Aktive Vorgaben werden nach der halben Rückfallzeit erneut geschrieben.

    Am echten GEN24 verlängern Lesezugriffe die Rückfallzeit des Speichers nicht.
    """
    from unittest.mock import patch

    from custom_components.fronius_modbus_tcp.api import FroniusModbusClient

    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    await _enable_control(hass, entry)
    coordinator = entry.runtime_data
    mode = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, "33333333_battery_mode"
    )
    await hass.services.async_call(
        "select", "select_option", {"entity_id": mode, "option": "hold"}, blocking=True
    )
    await hass.async_block_till_done()

    original = FroniusModbusClient.set_storage_limits
    calls: list[dict] = []

    async def spy(self, info, **kwargs):
        calls.append(kwargs)
        return await original(self, info, **kwargs)

    with patch.object(FroniusModbusClient, "set_storage_limits", spy):
        # gerade geschrieben → noch nicht erneuern
        await coordinator.async_refresh()
        assert not calls
        # halbe Rückfallzeit vorbei → Grenzen und StorCtl_Mod neu schreiben
        coordinator._controls_written -= coordinator.revert_seconds / 2
        await coordinator.async_refresh()
        assert calls == [{"revert_seconds": coordinator.revert_seconds, "refresh": True}]
        assert hass.states.get(mode).state == "hold"
        # danach erst wieder nach der halben Rückfallzeit
        await coordinator.async_refresh()
        assert len(calls) == 1

        # ohne aktive Vorgabe wird nichts geschrieben
        await hass.services.async_call(
            "select", "select_option", {"entity_id": mode, "option": "auto"}, blocking=True
        )
        await hass.async_block_till_done()
        calls.clear()
        coordinator._controls_written -= coordinator.revert_seconds
        await coordinator.async_refresh()
        assert not calls

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_scan_interval_option(hass: HomeAssistant, gen24) -> None:
    """Abfrageintervall einstellbar; die Rückfallzeit überdauert mindestens drei Abfragen."""
    from datetime import timedelta

    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    assert entry.runtime_data.update_interval == timedelta(seconds=10)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    # außerhalb 5–60 s wird abgelehnt
    with pytest.raises(Exception):  # noqa: B017 - InvalidData aus dem Schema
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ALLOW_CONTROL: True, CONF_SCAN_INTERVAL: 2}
        )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_ALLOW_CONTROL: True, CONF_SCAN_INTERVAL: 45}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_SCAN_INTERVAL] == 45

    coordinator = entry.runtime_data
    assert coordinator.update_interval == timedelta(seconds=45)
    # 3 × 45 s = 135 s Mindestwert; Standard 300 s bleibt
    assert coordinator.min_revert_seconds == 135
    assert coordinator.revert_seconds == 300
    ent_reg = er.async_get(hass)
    revert = ent_reg.async_get_entity_id("number", DOMAIN, "33333333_revert_time")
    assert hass.states.get(revert).attributes["min"] == 135
    with pytest.raises(Exception):  # noqa: B017 - ServiceValidationError
        await hass.services.async_call(
            "number", "set_value", {"entity_id": revert, "value": 60}, blocking=True
        )
    assert coordinator.revert_seconds == 300

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_multiple_meters(hass: HomeAssistant, socket_enabled) -> None:
    """Weitere Smart Meter: eigenes Gerät je Zähler, eigene Werte, Fehler im Formular."""
    server = sim.FroniusSimulator(
        {
            1: sim.gen24_plus_float(),
            200: sim.meter_213(),
            201: sim.meter_213(serial="M0000002", power=750.0),
        }
    )
    await server.start()
    try:
        async def _try(extra: str):
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            return await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_HOST: "127.0.0.1",
                    CONF_PORT: server.port,
                    CONF_UNIT_ID: 1,
                    CONF_EXTRA_METER_UNIT_IDS: extra,
                },
            )

        result = await _try("201, abc")
        assert result["errors"] == {CONF_EXTRA_METER_UNIT_IDS: "invalid_meter_list"}
        result = await _try("201, 300")
        assert result["errors"] == {CONF_EXTRA_METER_UNIT_IDS: "invalid_meter_list"}
        result = await _try("201, 202")
        assert result["errors"] == {CONF_EXTRA_METER_UNIT_IDS: "meter_not_found"}

        # Hauptzähler (200, automatisch gefunden) und Wechselrichter fallen aus der Liste
        result = await _try("200; 201, 201, 1")
        assert result["type"] is FlowResultType.CREATE_ENTRY, result
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.data[CONF_METER_UNIT_ID] == 200
        assert entry.data[CONF_EXTRA_METER_UNIT_IDS] == [201]

        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        assert _state(hass, ent_reg, "meter_M0000001_meter_power").state == "-1500.0"
        assert _state(hass, ent_reg, "meter_M0000002_meter_power").state == "750.0"
        primary = _find_device(dev_reg, entry, "meter_M0000001")
        second = _find_device(dev_reg, entry, "meter_M0000002")
        assert primary.name == "Smart Meter TS 65A-3"
        assert second.name == "Smart Meter TS 65A-3 (201)"
        assert second.via_device_id == primary.via_device_id

        coordinator = entry.runtime_data
        assert coordinator.meter.unit_id == 200
        assert sorted(coordinator.meters) == [200, 201]
        assert coordinator.data.values["201:meter_power"] == 750.0

        # Zweiter Zähler fällt aus: nur seine Entitäten werden unavailable
        del server.units[201]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert _state(hass, ent_reg, "meter_M0000002_meter_power").state == "unavailable"
        assert _state(hass, ent_reg, "meter_M0000001_meter_power").state == "-1500.0"

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_revert_time_applies_to_active_presets(hass: HomeAssistant, gen24) -> None:
    """Geänderte Rückfallzeit wirkt sofort auf aktive Vorgaben, nicht auf inaktive."""
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    await _enable_control(hass, entry)
    ent_reg = er.async_get(hass)
    eid = lambda domain, key: ent_reg.async_get_entity_id(domain, DOMAIN, f"33333333_{key}")  # noqa: E731
    revert = eid("number", "revert_time")
    coordinator = entry.runtime_data
    controls = coordinator.inverter.models[123][0]
    storage = coordinator.inverter.models[124][0]

    async def call(domain: str, service: str, entity_id: str, **data) -> None:
        await hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await hass.async_block_till_done()

    async def read(address: int, count: int) -> list[int]:
        return await coordinator.client.read(1, address, count)

    # Simulator: Leistungsbegrenzung 70 % aktiv, Einspeisung ein, Speichergrenzen aus
    await call("number", "set_value", revert, value=900)
    assert await read(controls + 3, 5) == [7000, 0, 900, 0, 1]
    assert await read(controls, 3) == [0, 0, 1]  # Conn unberührt
    assert await read(storage + 13, 1) == [0]  # Speicher unberührt

    # Standby und Entladegrenze aktivieren, dann Rückfallzeit erneut ändern
    await call("switch", "turn_off", eid("switch", "feed_in_enabled"))
    await call("switch", "turn_on", eid("switch", "battery_discharge_limit_active"))
    await coordinator.async_refresh()
    await call("number", "set_value", revert, value=1200)
    assert await read(controls + 3, 5) == [7000, 0, 1200, 0, 1]
    assert await read(controls, 3) == [0, 1200, 0]
    assert await read(storage + 13, 1) == [1200]
    assert await read(storage + 3, 1) == [2]  # Modus unverändert

    # Alles aus → eine weitere Änderung schreibt nichts mehr
    await call("switch", "turn_off", eid("switch", "power_limit_active"))
    await call("switch", "turn_on", eid("switch", "feed_in_enabled"))
    await call("switch", "turn_off", eid("switch", "battery_discharge_limit_active"))
    await coordinator.async_refresh()
    await call("number", "set_value", revert, value=600)
    assert coordinator.revert_seconds == 600
    assert (await read(controls + 5, 1)) == [1200]
    assert (await read(storage + 13, 1)) == [1200]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_start_while_inverter_unreachable(
    hass: HomeAssistant, socket_enabled, caplog
) -> None:
    """Gerät beim Start nicht erreichbar (nachts): Start mit gespeicherter Struktur."""
    from homeassistant.config_entries import ConfigEntryState

    from custom_components.fronius_modbus_tcp.coordinator import structure_store

    devices = {1: sim.gen24_plus_float(), 200: sim.meter_213()}
    server = sim.FroniusSimulator(devices)
    await server.start()
    port = server.port
    entry = await _setup(hass, port)
    ent_reg = er.async_get(hass)
    stored = await structure_store(hass, entry.entry_id).async_load()
    assert stored["inverter"]["model"] == "Symo GEN24 10.0 Plus"
    assert list(stored["meters"]) == ["200"]
    power = ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_ac_power")
    meter_power = ent_reg.async_get_entity_id("sensor", DOMAIN, "meter_M0000001_meter_power")
    before = {
        e.unique_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }

    # Gerät weg, Home Assistant startet neu
    assert await hass.config_entries.async_unload(entry.entry_id)
    await server.stop()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data
    assert coordinator.started_from_cache
    (start,) = [
        r for r in caplog.records if "Start mit der zuletzt erkannten" in r.getMessage()
    ]
    assert start.levelname == "INFO"  # Gerät antwortet nur nicht
    assert coordinator.inverter.models[113] == tuple(stored["inverter"]["models"]["113"])
    assert coordinator.meter is not None and coordinator.meter.serial_number == "M0000001"
    # Entitäten sind da, aber nicht verfügbar; es kommen keine neuen hinzu
    assert hass.states.get(power).state == "unavailable"
    assert hass.states.get(meter_power).state == "unavailable"
    after = {
        e.unique_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }
    assert after == before
    assert "33333333_temperature_heatsink" not in after  # nie unterstützt

    # Gerät antwortet wieder → Eintrag lädt neu, Werte kommen
    server = sim.FroniusSimulator(devices)
    server.port = port
    await server.start()
    try:
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert "Eintrag wird neu geladen" in caplog.text
        assert not entry.runtime_data.started_from_cache
        assert hass.states.get(power).state not in ("unknown", "unavailable")
        assert hass.states.get(meter_power).state == "-1500.0"
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()

    # Eintrag löschen entfernt die gespeicherte Struktur
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await structure_store(hass, entry.entry_id).async_load() is None


async def test_first_start_needs_device(hass: HomeAssistant, socket_enabled) -> None:
    """Ohne gespeicherte Struktur bleibt es beim erneuten Versuch (kein Start ins Leere)."""
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="33333333",
        data={
            CONF_HOST: "127.0.0.1",
            CONF_PORT: sim.free_port(),
            CONF_UNIT_ID: 1,
            CONF_METER_UNIT_ID: None,
        },
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_unload(entry.entry_id)


async def test_dhcp_discovery(hass: HomeAssistant, gen24, gen24_plain) -> None:
    """DHCP: Gerät vorschlagen, neue IP-Adresse übernehmen, ohne Modbus nichts tun."""
    from unittest.mock import patch

    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

    flow_module = "custom_components.fronius_modbus_tcp.config_flow"

    async def _discover(ip: str, port: int):
        # Der Simulator lauscht nicht auf Port 502
        with patch(f"{flow_module}.DEFAULT_PORT", port):
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": config_entries.SOURCE_DHCP},
                data=DhcpServiceInfo(ip=ip, hostname="fronius", macaddress="0003ac112233"),
            )
            await hass.async_block_till_done()
            return result

    # Kein Modbus unter der Adresse → still abbrechen
    result = await _discover("127.0.0.1", sim.free_port())
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"

    # Gerät antwortet → Formular mit vorgeschlagenem Host, Einrichtung wie gewohnt
    result = await _discover("127.0.0.1", gen24.port)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    flow = hass.config_entries.flow.async_get(result["flow_id"])
    assert flow["context"]["title_placeholders"] == {
        "name": "Symo GEN24 10.0 Plus (127.0.0.1)"
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "127.0.0.1",
            CONF_PORT: gen24.port,
            CONF_UNIT_ID: 1,
            CONF_METER_UNIT_ID: 0,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]

    # Gleiche Adresse erneut gesehen → schon eingerichtet
    result = await _discover("127.0.0.1", gen24.port)
    assert result["reason"] == "already_configured"

    # Gleiches Gerät unter neuer Adresse → Host wird aktualisiert, Eintrag lädt neu.
    # Der Eintrag steht dazu auf einer alten Adresse (TEST-NET, nie kontaktiert).
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: "192.0.2.10"}
    )
    result = await _discover("127.0.0.1", gen24.port)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "127.0.0.1"
    await hass.async_block_till_done()
    assert entry.runtime_data.last_update_success

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def test_icons_match_translations() -> None:
    """Jedes Symbol gehört zu einer vorhandenen Entität (Tippfehler fallen sonst nicht auf)."""
    import json
    from pathlib import Path

    base = Path(__file__).parents[1] / "custom_components" / DOMAIN
    icons = json.loads((base / "icons.json").read_text())["entity"]
    names = json.loads((base / "strings.json").read_text())["entity"]
    for platform, entries in icons.items():
        for key, icon in entries.items():
            assert key in names[platform], f"{platform}.{key}"
            assert icon["default"].startswith("mdi:")


async def test_no_deprecated_home_assistant_apis(hass: HomeAssistant, gen24, caplog) -> None:
    """Einrichtung mit Zähler und Steuerung meldet keine veralteten Aufrufe.

    Home Assistant protokolliert veraltete Aufrufe einer Custom Integration als
    "Detected that custom integration '<domain>' …" (z. B. via_device statt
    via_device_id in neueren Versionen).
    """
    entry = await _setup(hass, gen24.port)
    await _enable_control(hass, entry)
    assert f"custom integration '{DOMAIN}'" not in caplog.text

    from custom_components.fronius_modbus_tcp.entity import VIA_DEVICE_ID

    dev_reg = dr.async_get(hass)
    inverter_dev = _find_device(dev_reg, entry, "33333333")
    meter_dev = _find_device(dev_reg, entry, "meter_M0000001")
    assert meter_dev.via_device_id == inverter_dev.id
    if VIA_DEVICE_ID:
        assert entry.runtime_data.inverter_registry_id == inverter_dev.id

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_device_id_stable_when_serial_changes(
    hass: HomeAssistant, gen24, caplog
) -> None:
    """Datamanager meldet einen Ersatzwert statt der Seriennummer (oder umgekehrt):
    Gerät und Entitäten behalten die Kennung aus der Einrichtung."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="PMC0000001",  # beim Einrichten gemeldet, jetzt liefert das Gerät 33333333
        data={CONF_HOST: "127.0.0.1", CONF_PORT: gen24.port, CONF_UNIT_ID: 1},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    assert _find_device(dev_reg, entry, "PMC0000001")
    identifiers = {
        i for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
        for i in d.identifiers
    }
    assert (DOMAIN, "33333333") not in identifiers
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "PMC0000001_ac_power")
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_ac_power") is None
    assert "meldet die Seriennummer 33333333 statt PMC0000001" in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_reload_without_update_listener(hass: HomeAssistant, gen24) -> None:
    """Optionen laden über OptionsFlowWithReload neu, ohne eigenen Update-Listener.

    Ein Listener würde sich mit dem Neuladen nach Reconfigure doppeln; Home
    Assistant 2026.12 meldet das ("has an update listener and should use it for
    scheduling a reload").
    """
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    assert entry.update_listeners == []
    await _enable_control(hass, entry)
    ent_reg = er.async_get(hass)
    domains = {e.domain for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}
    assert {"number", "switch"} <= domains
    assert entry.update_listeners == []
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_disabling_control_removes_control_entities(
    hass: HomeAssistant, gen24
) -> None:
    """Steuerung aus: Zahl-/Schalter-Entitäten verschwinden statt "unavailable"
    zu bleiben, die Anzeige-Sensoren kommen zurück (am echten GEN24 gefunden)."""
    entry = await _setup(hass, gen24.port, **{CONF_METER_UNIT_ID: 0})
    await _enable_control(hass, entry)
    ent_reg = er.async_get(hass)

    def domains() -> set[str]:
        return {e.domain for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}

    assert {"number", "switch"} <= domains()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_ALLOW_CONTROL: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert domains() == {"sensor", "binary_sensor"}
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "33333333_power_limit")
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("datamanager", [False, True], ids=["gen24", "datamanager"])
async def test_slower_polling_while_inverter_offline(
    hass: HomeAssistant, socket_enabled, caplog, datamanager: bool
) -> None:
    """Wechselrichter antwortet nicht mehr: seltener abfragen.

    Datamanager-Geräte schalten nachts ab (alle 5 Minuten nachsehen), GEN24 laufen
    durch – ein Ausfall ist meist kurz, daher jede Minute.
    """
    import logging
    from datetime import timedelta

    from custom_components.fronius_modbus_tcp.const import (
        OFFLINE_FAILURE_THRESHOLD,
        OFFLINE_SCAN_INTERVAL,
        OFFLINE_SCAN_INTERVAL_ALWAYS_ON,
    )

    caplog.set_level(logging.INFO, logger="custom_components.fronius_modbus_tcp")
    if datamanager:
        devices = {1: (sim.datamanager_hybrid_int(), sim.fronius_registers())}
        offline = OFFLINE_SCAN_INTERVAL
        hint = "bei Datamanager-Geräten nachts üblich"
        switched = "Abfrage nur noch alle 5 Minuten"
    else:
        devices = {1: sim.gen24_plus_float(), 200: sim.meter_213()}
        offline = OFFLINE_SCAN_INTERVAL_ALWAYS_ON
        hint = "Netzwerk oder Neustart des Wechselrichters?"
        switched = "Abfrage nur noch jede Minute"
    server = sim.FroniusSimulator(devices)
    await server.start()
    port = server.port
    entry = await _setup(hass, port)
    coordinator = entry.runtime_data
    normal = timedelta(seconds=coordinator.scan_interval_seconds)
    assert coordinator.update_interval == normal

    await server.stop()
    for attempt in range(1, OFFLINE_FAILURE_THRESHOLD + 1):
        await coordinator.async_refresh()
        assert not coordinator.last_update_success
        expected = offline if attempt == OFFLINE_FAILURE_THRESHOLD else normal
        assert coordinator.update_interval == expected
    assert hint in caplog.text
    # Gerät antwortet nur nicht: Home Assistants "Error fetching" kommt als INFO
    fetching = [r for r in caplog.records if "Error fetching" in r.getMessage()]
    assert fetching and all(r.levelname == "INFO" for r in fetching)
    assert switched in caplog.text
    # Weitere Fehlversuche ändern nichts mehr
    await coordinator.async_refresh()
    assert coordinator.update_interval == offline
    assert caplog.text.count("Abfrage nur noch") == 1

    server = sim.FroniusSimulator(devices)
    server.port = port
    await server.start()
    try:
        await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert coordinator.update_interval == normal
        assert "Wechselrichter antwortet wieder; Abfrage wieder alle 10 Sekunden" in caplog.text
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()


async def test_fast_meter_power(hass: HomeAssistant, gen24) -> None:
    """Option: Netzleistung zusätzlich schnell lesen."""
    from datetime import timedelta

    from custom_components.fronius_modbus_tcp.const import CONF_METER_POWER_INTERVAL

    entry = await _setup(hass, gen24.port)
    assert entry.runtime_data.meter_power_coordinator is None  # Standard: aus
    ent_reg = er.async_get(hass)
    power = ent_reg.async_get_entity_id("sensor", DOMAIN, "meter_M0000001_meter_power")
    assert hass.states.get(power).state == "-1500.0"

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_ALLOW_CONTROL: False, CONF_SCAN_INTERVAL: 10, CONF_METER_POWER_INTERVAL: 2},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_METER_POWER_INTERVAL] == 2
    coordinator = entry.runtime_data
    fast = coordinator.meter_power_coordinator
    assert fast is not None and fast.update_interval == timedelta(seconds=2)

    # Neue Netzleistung: das schnelle Lesen liefert sie vor der normalen Abfrage
    gen24.units[200] = sim.build_registers({200: sim.meter_213(power=-800.0)})[200]
    await fast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(power).state == "-800.0"
    assert coordinator.data.values["meter_power"] == -1500.0  # normale Abfrage

    # Wechselrichter antwortet nicht → schnelles Lesen setzt aus
    coordinator.last_update_success = False
    gen24.units[200] = sim.build_registers({200: sim.meter_213(power=-100.0)})[200]
    await fast.async_refresh()
    assert fast.data is None
    coordinator.last_update_success = True

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
