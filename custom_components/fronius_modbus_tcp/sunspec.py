"""SunSpec-Modelldefinitionen und Dekodierung (ohne Home-Assistant-Abhängigkeiten).

Offsets beziehen sich jeweils auf den Modellrumpf, also auf das erste Register
nach der Modell-ID und der Längenangabe. Quellen: docs/fronius/ (siehe CLAUDE.md).
"""

from __future__ import annotations

import math
import struct
from typing import Any

# Wechselrichter-Modelle -> Anzahl Phasen
INVERTER_FLOAT_MODELS: dict[int, int] = {111: 1, 112: 2, 113: 3}
INVERTER_INT_SF_MODELS: dict[int, int] = {101: 1, 102: 2, 103: 3}
# Zähler-Modelle -> Anzahl Phasen (214/204 = Dreieck, ohne Neutralleiter)
METER_FLOAT_MODELS: dict[int, int] = {211: 1, 212: 2, 213: 3, 214: 3}
METER_INT_SF_MODELS: dict[int, int] = {201: 1, 202: 2, 203: 3, 204: 3}
COMMON_MODEL = 1
CONTROLS_MODEL = 123
NAMEPLATE_MODEL = 120
STATUS_MODEL = 122
STORAGE_MODEL = 124
MPPT_MODEL = 160
END_MODEL = 0xFFFF

MPPT_HEADER_LEN = 8
MPPT_MODULE_LEN = 20

# Mindestlänge des Modellrumpfs, damit die Parser unten alle Register finden
# (höchster verwendeter Offset + 1). Kürzere Modelle werden nicht ausgewertet.
MIN_MODEL_LENGTH: dict[int, int] = {
    **dict.fromkeys(INVERTER_INT_SF_MODELS, 50),
    **dict.fromkeys(INVERTER_FLOAT_MODELS, 60),
    **dict.fromkeys(METER_INT_SF_MODELS, 53),
    **dict.fromkeys(METER_FLOAT_MODELS, 74),
    NAMEPLATE_MODEL: 25,
    STATUS_MODEL: 44,
    CONTROLS_MODEL: 24,
    STORAGE_MODEL: 24,
    MPPT_MODEL: MPPT_HEADER_LEN,
}

# Rollen der Module in Modell 160
ROLE_PV = "pv"
ROLE_BATTERY_CHARGE = "battery_charge"  # GEN24/Verto: "StCha n"
ROLE_BATTERY_DISCHARGE = "battery_discharge"  # GEN24/Verto: "StDisCha n"
ROLE_BATTERY_HYBRID = "battery_hybrid"  # Symo Hybrid: String 2, nur Betrag

# SunSpec "St" (Operating State)
STATUS: dict[int, str] = {
    1: "off",
    2: "sleeping",
    3: "starting",
    4: "mppt",
    5: "throttled",
    6: "shutting_down",
    7: "fault",
    8: "standby",
}

# Fronius-spezifischer Status "StVnd" (Datamanager; beim GEN24 identisch mit St)
STATUS_VENDOR: dict[int, str] = {
    **STATUS,
    9: "no_solarnet",
    10: "no_inverter_comm",
    11: "sn_overcurrent",
    12: "bootload",
    13: "afci",
}

# SunSpec "Evt1" (Bitfeld im Inverter-Modell); Texte aus der Fronius-Tabelle
# docs/fronius/archiv_1.1.7/csv/Fronius_State_Codes_Event_Flags_1_0/Evt1.csv
SUNSPEC_EVENTS: dict[int, str] = {
    0x0001: "Ground fault",
    0x0002: "DC over voltage",
    0x0004: "AC disconnect open",
    0x0008: "DC disconnect open",
    0x0010: "Grid shutdown",
    0x0020: "Cabinet open",
    0x0040: "Manual shutdown",
    0x0080: "Over temperature",
    0x0100: "Frequency above limit",
    0x0200: "Frequency under limit",
    0x0400: "AC voltage above limit",
    0x0800: "AC voltage under limit",
    0x1000: "Blown string fuse",
    0x2000: "Under temperature",
    0x4000: "Generic memory or communication error",
    0x8000: "Hardware test failure",
}

# Modell 124 "ChaSt"
STORAGE_STATE: dict[int, str] = {
    1: "off",
    2: "empty",
    3: "discharging",
    4: "charging",
    5: "full",
    6: "holding",
    7: "testing",
}

# Modell 124 "StorCtl_Mod" (Bit 0 = Ladegrenze aktiv, Bit 1 = Entladegrenze aktiv)
STORAGE_CONTROL_MODE: dict[int, str] = {
    0: "none",
    1: "charge_limit",
    2: "discharge_limit",
    3: "charge_and_discharge_limit",
}

# Modell 124 "ChaGriSet"
STORAGE_GRID_CHARGING: dict[int, str] = {0: "pv", 1: "grid"}


# Fronius-Register (nur Datamanager, 0-basierte Adressen; Handbuch 42,0410,2049
# Kapitel "Fronius Register": Register 212-216 und 500-513, 1-basiert)
FRONIUS_SITE_ADDRESS = 499  # F_Site_Power (500-501) … F_Site_Energy_Total (510-513)
FRONIUS_SITE_COUNT = 14
FRONIUS_STATE_CODE_ADDRESS = 213  # F_Active_State_Code (214)
FRONIUS_RESET_EVENTS_ADDRESS = 214  # F_Reset_All_Event_Flags (215), 0xFFFF schreiben
FRONIUS_RESET_VALUE = 0xFFFF

# Offsets im Rumpf von Modell 123 (Immediate Controls)
CTRL_CONN_WIN_TMS = 0  # Conn_WinTms, Conn_RvrtTms, Conn
CTRL_WMAXLIMPCT = 3  # WMaxLimPct, _WinTms, _RvrtTms, _RmpTms, WMaxLim_Ena
CTRL_WMAXLIM_ENA = 7
CTRL_WMAXLIMPCT_SF = 21
# Offsets im Rumpf von Modell 124 (Basic Storage Controls)
STOR_CTL_MOD = 3  # Bit 0 = Ladegrenze aktiv, Bit 1 = Entladegrenze aktiv
STOR_MINRSVPCT = 5
STOR_OUTWRTE = 10  # OutWRte, InWRte (direkt hintereinander)
STOR_INWRTE = 11
STOR_RVRTTMS = 13  # InOutWRte_RvrtTms
STOR_CHAGRISET = 15
STOR_MINRSVPCT_SF = 19
STOR_INOUTWRTE_SF = 23
STOR_BIT_CHARGE = 0x1
STOR_BIT_DISCHARGE = 0x2
STATE_CODE_OK = "OK"
MAX_STATE_LENGTH = 255  # Home Assistant begrenzt Zustände auf 255 Zeichen

# EvtVnd-Fehlerklassen, die im normalen Tagesablauf auftreten (Abschalten am Abend,
# Anlaufen am Morgen) und deshalb nicht als Fehler zählen: (Register, Bit).
# In allen Fronius-Familien gleich belegt (EvtVnd1_4_*.csv).
INFO_EVENT_CLASSES: frozenset[tuple[int, int]] = frozenset(
    {
        (1, 0x20),  # Power low (State Code 306)
        (1, 0x40),  # DC low (307, 310, 522, 523)
    }
)


# --- Basis-Dekoder (liefern None für "nicht implementiert") -----------------


def to_str(regs: list[int]) -> str:
    raw = b"".join(struct.pack(">H", r) for r in regs)
    return raw.decode("ascii", errors="ignore").replace("\x00", "").strip()


def to_uint16(reg: int) -> int | None:
    return None if reg == 0xFFFF else reg


def to_int16(reg: int) -> int | None:
    if reg == 0x8000:
        return None
    return reg - 0x10000 if reg & 0x8000 else reg


def to_uint32(regs: list[int]) -> int | None:
    value = (regs[0] << 16) | regs[1]
    return None if value == 0xFFFFFFFF else value


def to_uint64(regs: list[int]) -> int | None:
    value = 0
    for reg in regs[:4]:
        value = (value << 16) | reg
    return None if value == 0xFFFFFFFFFFFFFFFF else value


def to_acc64(regs: list[int]) -> int | None:
    value = to_uint64(regs)
    return value or None


def to_acc32(regs: list[int]) -> int | None:
    value = (regs[0] << 16) | regs[1]
    return None if value == 0 else value


def to_float32(regs: list[int]) -> float | None:
    value = struct.unpack(">f", struct.pack(">HH", regs[0], regs[1]))[0]
    return None if math.isnan(value) or math.isinf(value) else value


def scale(value: int | None, sf: int | None, digits: int = 3) -> float | None:
    if value is None or sf is None:
        return None
    return round(value * 10**sf, digits)


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _enum(value: int | None, mapping: dict[int, str]) -> str | None:
    return None if value is None else mapping.get(value)


def _sum_or_none(values: list[float | None], digits: int) -> float | None:
    """Summe, aber None, sobald ein Summand fehlt (Teilsummen wären irreführend)."""
    known = [value for value in values if value is not None]
    return round(sum(known), digits) if len(known) == len(values) else None


def _positive(value: float | None) -> float | None:
    """Zählerstände von 0 als "nicht verfügbar" behandeln (verhindert Resets)."""
    return value if value else None


def _float_reader(regs: list[int]):
    def f(offset: int, digits: int = 2) -> float | None:
        return _round(to_float32(regs[offset : offset + 2]), digits)

    return f


# --- Wechselrichter (Modelle 111-113, float) -------------------------------


def parse_inverter_float(regs: list[int]) -> dict[str, Any]:
    f = _float_reader(regs)
    status = to_uint16(regs[46])
    status_vendor = to_uint16(regs[47])
    return {
        "ac_current": f(0),
        "ac_current_a": f(2),
        "ac_current_b": f(4),
        "ac_current_c": f(6),
        "ac_voltage_ab": f(8, 1),
        "ac_voltage_bc": f(10, 1),
        "ac_voltage_ca": f(12, 1),
        "ac_voltage_an": f(14, 1),
        "ac_voltage_bn": f(16, 1),
        "ac_voltage_cn": f(18, 1),
        "ac_power": f(20, 1),
        "ac_frequency": f(22),
        "ac_apparent_power": f(24, 1),
        "ac_reactive_power": f(26, 1),
        "ac_power_factor": f(28),
        "ac_energy": _positive(f(30, 0)),
        "dc_current": f(32),
        "dc_voltage": f(34, 1),
        "dc_power": f(36, 1),
        "temperature_cabinet": f(38, 1),
        "temperature_heatsink": f(40, 1),
        "temperature_transformer": f(42, 1),
        "temperature_other": f(44, 1),
        "status": _enum(status, STATUS),
        "status_vendor": _enum(status_vendor, STATUS_VENDOR),
        "events": to_uint32(regs[48:50]),
        "evt_vnd": [to_uint32(regs[i : i + 2]) for i in (52, 54, 56, 58)],
    }


# --- Wechselrichter (Modelle 101-103, Integer + Scale Factor) --------------


def parse_inverter_int_sf(regs: list[int]) -> dict[str, Any]:
    a_sf = to_int16(regs[4])
    v_sf = to_int16(regs[11])
    w_sf = to_int16(regs[13])
    hz_sf = to_int16(regs[15])
    va_sf = to_int16(regs[17])
    var_sf = to_int16(regs[19])
    pf_sf = to_int16(regs[21])
    wh_sf = to_int16(regs[24])
    dca_sf = to_int16(regs[26])
    dcv_sf = to_int16(regs[28])
    dcw_sf = to_int16(regs[30])
    tmp_sf = to_int16(regs[35])

    status = to_uint16(regs[36])
    status_vendor = to_uint16(regs[37])
    return {
        "ac_current": scale(to_uint16(regs[0]), a_sf),
        "ac_current_a": scale(to_uint16(regs[1]), a_sf),
        "ac_current_b": scale(to_uint16(regs[2]), a_sf),
        "ac_current_c": scale(to_uint16(regs[3]), a_sf),
        "ac_voltage_ab": scale(to_uint16(regs[5]), v_sf),
        "ac_voltage_bc": scale(to_uint16(regs[6]), v_sf),
        "ac_voltage_ca": scale(to_uint16(regs[7]), v_sf),
        "ac_voltage_an": scale(to_uint16(regs[8]), v_sf),
        "ac_voltage_bn": scale(to_uint16(regs[9]), v_sf),
        "ac_voltage_cn": scale(to_uint16(regs[10]), v_sf),
        "ac_power": scale(to_int16(regs[12]), w_sf),
        "ac_frequency": scale(to_uint16(regs[14]), hz_sf),
        "ac_apparent_power": scale(to_int16(regs[16]), va_sf),
        "ac_reactive_power": scale(to_int16(regs[18]), var_sf),
        "ac_power_factor": scale(to_int16(regs[20]), pf_sf),
        "ac_energy": scale(to_acc32(regs[22:24]), wh_sf, 0),
        "dc_current": scale(to_uint16(regs[25]), dca_sf),
        "dc_voltage": scale(to_uint16(regs[27]), dcv_sf),
        "dc_power": scale(to_int16(regs[29]), dcw_sf),
        "temperature_cabinet": scale(to_int16(regs[31]), tmp_sf),
        "temperature_heatsink": scale(to_int16(regs[32]), tmp_sf),
        "temperature_transformer": scale(to_int16(regs[33]), tmp_sf),
        "temperature_other": scale(to_int16(regs[34]), tmp_sf),
        "status": _enum(status, STATUS),
        "status_vendor": _enum(status_vendor, STATUS_VENDOR),
        "events": to_uint32(regs[38:40]),
        "evt_vnd": [to_uint32(regs[i : i + 2]) for i in (42, 44, 46, 48)],
    }


# --- MPPT (Modell 160, Multiple MPPT Inverter Extension) --------------------


def mppt_module_count(regs: list[int]) -> int:
    return to_uint16(regs[6]) or 0


def mppt_complete(regs: list[int]) -> bool:
    """Enthält der Rumpf alle Module, die der Kopf ankündigt?"""
    return len(regs) >= MPPT_HEADER_LEN + mppt_module_count(regs) * MPPT_MODULE_LEN


def mppt_module_names(regs: list[int]) -> list[str]:
    """Rohe Modulnamen (IDStr); leer, wenn nicht unterstützt."""
    names = []
    for i in range(mppt_module_count(regs)):
        base = MPPT_HEADER_LEN + i * MPPT_MODULE_LEN
        names.append(to_str(regs[base + 1 : base + 9]))
    return names


def mppt_roles(names: list[str], hybrid_storage: bool) -> list[str]:
    """Rolle jedes Moduls bestimmen.

    GEN24 Plus / Verto Plus kennzeichnen den Batterieanschluss über die Namen
    "StCha n" (Laden) und "StDisCha n" (Entladen). Beim Symo Hybrid
    (Datamanager) ist String 2 der Speicher – erkennbar nur am Modell 124.
    """
    roles = []
    for name in names:
        lower = name.lower()
        if lower.startswith("stdischa"):
            roles.append(ROLE_BATTERY_DISCHARGE)
        elif lower.startswith("stcha"):
            roles.append(ROLE_BATTERY_CHARGE)
        else:
            roles.append(ROLE_PV)
    if hybrid_storage and len(roles) == 2 and roles == [ROLE_PV, ROLE_PV]:
        roles[1] = ROLE_BATTERY_HYBRID
    return roles


def parse_mppt(regs: list[int]) -> list[dict[str, float | None]]:
    """Messwerte je Modul (Reihenfolge wie im Gerät)."""
    dca_sf = to_int16(regs[0])
    dcv_sf = to_int16(regs[1])
    dcw_sf = to_int16(regs[2])
    dcwh_sf = to_int16(regs[3])
    modules = []
    for i in range(mppt_module_count(regs)):
        base = MPPT_HEADER_LEN + i * MPPT_MODULE_LEN
        modules.append(
            {
                "dc_current": scale(to_uint16(regs[base + 9]), dca_sf),
                "dc_voltage": scale(to_uint16(regs[base + 10]), dcv_sf),
                "dc_power": scale(to_uint16(regs[base + 11]), dcw_sf),
                "dc_energy": scale(
                    to_acc32(regs[base + 12 : base + 14]), dcwh_sf, 0
                ),
            }
        )
    return modules


def combine_mppt(
    modules: list[dict[str, float | None]],
    roles: list[str],
    inverter_dc_power: float | None,
) -> dict[str, Any]:
    """PV-Strings und Batterieanschluss aus Modell 160 in Sensorwerte umsetzen.

    Vorzeichen der Batterieleistung: positiv = Entladen, negativ = Laden.
    """
    values: dict[str, Any] = {}
    pv_powers: list[float | None] = []
    pv_currents: list[float | None] = []
    charge = discharge = hybrid = None

    for index, (module, role) in enumerate(zip(modules, roles, strict=False), 1):
        if role == ROLE_PV:
            for field, value in module.items():
                values[f"mppt_{index}_{field}"] = value
            pv_powers.append(module["dc_power"])
            pv_currents.append(module["dc_current"])
        elif role == ROLE_BATTERY_CHARGE:
            charge = module
        elif role == ROLE_BATTERY_DISCHARGE:
            discharge = module
        elif role == ROLE_BATTERY_HYBRID:
            hybrid = module

    if pv_powers:
        values["pv_power"] = _sum_or_none(pv_powers, 1)
        # Summe der String-Ströme (eine Gesamtspannung gibt es bei mehreren
        # Strings nicht – die Spannung bleibt nur je String verfügbar)
        values["pv_current"] = _sum_or_none(pv_currents, 2)

    if charge is not None or discharge is not None:
        charge_power = charge["dc_power"] if charge else None
        discharge_power = discharge["dc_power"] if discharge else None
        values["battery_charge_power"] = charge_power
        values["battery_discharge_power"] = discharge_power
        values["battery_power"] = (
            None
            if charge_power is None or discharge_power is None
            else round(discharge_power - charge_power, 1)
        )
        # Bis FW 1.30 ist das gerade inaktive Modul 0 → größten Wert nehmen
        voltages = [
            m["dc_voltage"] for m in (charge, discharge) if m and m["dc_voltage"]
        ]
        values["battery_voltage"] = max(voltages) if voltages else None
        values["battery_charge_energy"] = charge["dc_energy"] if charge else None
        values["battery_discharge_energy"] = (
            discharge["dc_energy"] if discharge else None
        )

    if hybrid is not None:
        # Symo Hybrid: nur Betrag; Richtung aus DCW des Inverter-Modells ableiten
        # (Entladen: DCW = PV + Bat, Laden: DCW = PV − Bat)
        power = hybrid["dc_power"]
        pv = pv_powers[0] if pv_powers else None
        battery_power = None
        if power == 0:
            battery_power = 0.0
        elif power is not None and pv is not None and inverter_dc_power is not None:
            discharging = abs(inverter_dc_power - (pv + power)) <= abs(
                inverter_dc_power - (pv - power)
            )
            battery_power = power if discharging else -power
        values["battery_power"] = battery_power
        values["battery_charge_power"] = (
            None if battery_power is None else max(-battery_power, 0.0)
        )
        values["battery_discharge_power"] = (
            None if battery_power is None else max(battery_power, 0.0)
        )
        values["battery_voltage"] = hybrid["dc_voltage"]

    return values


# --- Speicher (Modell 124, Basic Storage Controls) -------------------------


def storage_available(regs: list[int]) -> bool:
    """WChaMax = 0 bzw. nicht unterstützt bedeutet: kein Speicher vorhanden."""
    return bool(to_uint16(regs[0]))


def parse_storage(regs: list[int]) -> dict[str, Any]:
    in_out_sf = to_int16(regs[23])
    mode = to_uint16(regs[3])
    grid = to_uint16(regs[15])
    return {
        "battery_charge_limit_active": (
            None if mode is None else bool(mode & STOR_BIT_CHARGE)
        ),
        "battery_discharge_limit_active": (
            None if mode is None else bool(mode & STOR_BIT_DISCHARGE)
        ),
        "battery_grid_charging_allowed": None if grid is None else grid == 1,
        "battery_max_power": scale(to_uint16(regs[0]), to_int16(regs[16]), 0),
        "battery_control_mode": _enum(to_uint16(regs[3]), STORAGE_CONTROL_MODE),
        "battery_min_reserve": scale(to_uint16(regs[5]), to_int16(regs[19]), 2),
        "battery_soc": scale(to_uint16(regs[6]), to_int16(regs[20]), 2),
        "battery_state": _enum(to_uint16(regs[9]), STORAGE_STATE),
        "battery_discharge_limit": scale(to_int16(regs[10]), in_out_sf, 2),
        "battery_charge_limit": scale(to_int16(regs[11]), in_out_sf, 2),
        "battery_grid_charging": _enum(to_uint16(regs[15]), STORAGE_GRID_CHARGING),
    }


# --- Smart Meter (Modelle 211-214 float, 201-204 int+SF) --------------------


def parse_meter_float(regs: list[int]) -> dict[str, Any]:
    f = _float_reader(regs)
    return {
        "meter_current": f(0),
        "meter_current_a": f(2),
        "meter_current_b": f(4),
        "meter_current_c": f(6),
        "meter_voltage_an": f(10, 1),
        "meter_voltage_bn": f(12, 1),
        "meter_voltage_cn": f(14, 1),
        "meter_voltage_ab": f(18, 1),
        "meter_voltage_bc": f(20, 1),
        "meter_voltage_ca": f(22, 1),
        "meter_frequency": f(24),
        "meter_power": f(26, 1),
        "meter_power_a": f(28, 1),
        "meter_power_b": f(30, 1),
        "meter_power_c": f(32, 1),
        "meter_apparent_power": f(34, 1),
        "meter_reactive_power": f(42, 1),
        "meter_power_factor": f(50, 3),
        "meter_energy_export": _positive(f(58, 0)),
        "meter_energy_export_a": _positive(f(60, 0)),
        "meter_energy_export_b": _positive(f(62, 0)),
        "meter_energy_export_c": _positive(f(64, 0)),
        "meter_energy_import": _positive(f(66, 0)),
        "meter_energy_import_a": _positive(f(68, 0)),
        "meter_energy_import_b": _positive(f(70, 0)),
        "meter_energy_import_c": _positive(f(72, 0)),
    }


# Gesamtleistung allein (schnelles Lesen): Lage im Modellrumpf
METER_POWER_FLOAT_OFFSET = 26  # W, float32
METER_POWER_INT_SF_OFFSET = 16  # W, danach W_A, W_B, W_C, W_SF
METER_POWER_INT_SF_COUNT = 5


def parse_meter_power_float(regs: list[int]) -> float | None:
    """Gesamtleistung aus den 2 Registern ab METER_POWER_FLOAT_OFFSET."""
    return _float_reader(regs)(0, 1)


def parse_meter_power_int_sf(regs: list[int]) -> float | None:
    """Gesamtleistung aus den 5 Registern ab METER_POWER_INT_SF_OFFSET (W … W_SF)."""
    return scale(to_int16(regs[0]), to_int16(regs[4]), 3)


def parse_meter_int_sf(regs: list[int]) -> dict[str, Any]:
    a_sf = to_int16(regs[4])
    v_sf = to_int16(regs[13])
    hz_sf = to_int16(regs[15])
    w_sf = to_int16(regs[20])
    va_sf = to_int16(regs[25])
    var_sf = to_int16(regs[30])
    pf_sf = to_int16(regs[35])
    wh_sf = to_int16(regs[52])

    def i16(offset: int, sf: int | None, digits: int = 3) -> float | None:
        return scale(to_int16(regs[offset]), sf, digits)

    def wh(offset: int) -> float | None:
        return scale(to_acc32(regs[offset : offset + 2]), wh_sf, 0)

    # PF ist hier in Prozent → wie beim float-Modell als Faktor (−1…1) ausgeben
    pf = i16(31, pf_sf)
    return {
        "meter_current": i16(0, a_sf),
        "meter_current_a": i16(1, a_sf),
        "meter_current_b": i16(2, a_sf),
        "meter_current_c": i16(3, a_sf),
        "meter_voltage_an": i16(6, v_sf),
        "meter_voltage_bn": i16(7, v_sf),
        "meter_voltage_cn": i16(8, v_sf),
        "meter_voltage_ab": i16(10, v_sf),
        "meter_voltage_bc": i16(11, v_sf),
        "meter_voltage_ca": i16(12, v_sf),
        "meter_frequency": i16(14, hz_sf),
        "meter_power": i16(16, w_sf),
        "meter_power_a": i16(17, w_sf),
        "meter_power_b": i16(18, w_sf),
        "meter_power_c": i16(19, w_sf),
        "meter_apparent_power": i16(21, va_sf),
        "meter_reactive_power": i16(26, var_sf),
        "meter_power_factor": None if pf is None else round(pf / 100, 3),
        "meter_energy_export": wh(36),
        "meter_energy_export_a": wh(38),
        "meter_energy_export_b": wh(40),
        "meter_energy_export_c": wh(42),
        "meter_energy_import": wh(44),
        "meter_energy_import_a": wh(46),
        "meter_energy_import_b": wh(48),
        "meter_energy_import_c": wh(50),
    }


# --- Fronius-Register (Datamanager) -----------------------------------------


def parse_fronius_site(regs: list[int]) -> dict[str, Any]:
    """Anlagensummen aller Wechselrichter am Datamanager (W bzw. Wh, ohne SF).

    Tages- und Jahresenergie dürfen 0 sein (Tages-/Jahreswechsel) und werden
    daher nicht als "nicht verfügbar" behandelt.
    """
    return {
        "site_power": to_uint32(regs[0:2]),
        "site_energy_day": to_uint64(regs[2:6]),
        "site_energy_year": to_uint64(regs[6:10]),
        "site_energy_total": _positive(to_uint64(regs[10:14])),
    }


def parse_fronius_state_code(reg: int, table: dict[int, str]) -> dict[str, Any]:
    """Aktuell anliegender State Code des Wechselrichters mit Klartext.

    0 = kein State Code aktiv. Unbekannte Codes werden als Nummer angezeigt.
    """
    code = to_uint16(reg)
    if code is None:
        message = None
    elif code == 0:
        message = STATE_CODE_OK
    else:
        message = table.get(code, f"State code {code}")
    return {"state_code": code, "state_message": message}


# --- Immediate Controls (Modell 123, nur lesend) -----------------------------


def _flag(reg: int) -> bool | None:
    value = to_uint16(reg)
    return None if value is None else value == 1


def parse_controls(regs: list[int]) -> dict[str, Any]:
    """Aktuelle Vorgaben (Leistungsbegrenzung, cos φ, Blindleistung, Standby).

    Die Werte zeigen, was am Wechselrichter gerade eingestellt ist – z. B. eine
    Drosselung durch Netzbetreiber, EVU-Editor oder ein Modbus-Programm.
    """
    return {
        "feed_in_enabled": _flag(regs[2]),  # Conn: 1 = Einspeisebetrieb, 0 = Standby
        "power_limit": scale(to_uint16(regs[3]), to_int16(regs[21]), 2),
        "power_limit_active": _flag(regs[7]),  # WMaxLim_Ena
        "pf_setpoint": scale(to_int16(regs[8]), to_int16(regs[22]), 3),
        "pf_control_active": _flag(regs[12]),  # OutPFSet_Ena
        "var_limit": scale(to_int16(regs[14]), to_int16(regs[23]), 2),
        "var_control_active": _flag(regs[20]),  # VArPct_Ena
    }


# --- Nameplate (Modell 120, Nennwerte) ---------------------------------------


def parse_nameplate(regs: list[int]) -> dict[str, Any]:
    """Nennwerte des Wechselrichters und – bei Speichersystemen – der Batterie."""

    def u16(offset: int, sf_offset: int) -> float | None:
        return scale(to_uint16(regs[offset]), to_int16(regs[sf_offset]), 2)

    return {
        "rated_power": u16(1, 2),  # WRtg
        "rated_apparent_power": u16(3, 4),  # VARtg
        "rated_current": u16(10, 11),  # ARtg
        "battery_capacity": u16(17, 18),  # WHRtg
        "battery_max_charge_power": u16(21, 22),  # MaxChaRte
        "battery_max_discharge_power": u16(23, 24),  # MaxDisChaRte
    }


# --- Herstellerspezifische Ereignisse (EvtVnd1-4) ----------------------------


def parse_severity_events(evt_vnd: list[int | None]) -> dict[str, Any]:
    """GEN24/Tauro/Verto: EvtVnd1 = Schweregrad-Bits der Sicht "Customer".

    Bit 0 = mindestens ein aktiver Fehler, Bit 1 = Warnung, Bit 2 = Info
    (Registerkarte archiv_1.2.7, inverter_11x: EvtVnd1).
    """
    customer = evt_vnd[0]
    if customer is None:
        return {"error_active": None, "warning_active": None}
    return {
        "error_active": bool(customer & 0x1),
        "warning_active": bool(customer & 0x2),
    }


def parse_vendor_event_classes(
    evt_vnd: list[int | None], table: dict[tuple[int, int], str]
) -> dict[str, Any]:
    """Datamanager: jedes Bit in EvtVnd1-4 steht für eine Fehlerklasse.

    Unbekannte Bits werden als "EvtVnd<n> 0x…" angezeigt. "Power low" und
    "DC low" (Abend/Morgen) erscheinen im Text, zählen aber nicht als Fehler.
    """
    if all(value is None for value in evt_vnd):
        return {"error_active": None, "vendor_events": None}
    classes: list[str] = []
    error = False
    for register, value in enumerate(evt_vnd, start=1):
        if not value:
            continue
        for bit in range(32):
            mask = 1 << bit
            if value & mask:
                classes.append(table.get((register, mask), f"EvtVnd{register} 0x{mask:X}"))
                error |= (register, mask) not in INFO_EVENT_CLASSES
    message = "; ".join(dict.fromkeys(classes)) or STATE_CODE_OK
    return {
        "error_active": error,
        "vendor_events": message[:MAX_STATE_LENGTH],
    }


def parse_event_message(evt1: int | None) -> dict[str, Any]:
    """SunSpec-Ereignisse (Evt1) im Klartext, "OK" wenn keines aktiv ist."""
    if evt1 is None:
        return {"event_message": None}
    events = [
        SUNSPEC_EVENTS.get(1 << bit, f"Evt1 0x{1 << bit:X}")
        for bit in range(32)
        if evt1 & (1 << bit)
    ]
    message = "; ".join(events) or STATE_CODE_OK
    return {"event_message": message[:MAX_STATE_LENGTH]}


# --- Extended Measurements & Status (Modell 122) ------------------------------


def parse_status(regs: list[int]) -> dict[str, Any]:
    """64-bit-Energiezähler und Isolationswiderstand (Unterstützung je Gerät verschieden).

    ActWh ist genauer als WH aus dem Inverter-Modell ("may be imprecise", Fronius-
    Changelog 1.1.1) und wird als eigener Sensor geführt, damit die Statistik des
    bisherigen Gesamtenergie-Sensors nicht springt.
    """
    return {
        "ac_energy_lifetime": to_acc64(regs[3:7]),  # ActWh
        "isolation_resistance": scale(to_uint16(regs[42]), to_int16(regs[43]), 0),  # Ris
    }


def encode_power_limit(
    percent: float, sf: int | None, revert_seconds: int, enabled: bool
) -> list[int]:
    """Registerwerte WMaxLimPct … WMaxLim_Ena (5 Register, ein Schreibbefehl).

    Laut Handbuch werden alle fünf Register gemeinsam geschrieben; das Schreiben
    des ggf. read-only RmpTms ignoriert das Gerät ohne Exception. Beispiel 80 %
    bei SF −2 und 300 s Rückfallzeit: [8000, 0, 300, 0, 1].
    """
    if not 0 <= percent <= 100:
        raise ValueError(f"Leistungsbegrenzung {percent} % außerhalb 0–100 %")
    if sf is None:
        raise ValueError("Skalierungsfaktor WMaxLimPct_SF nicht verfügbar")
    raw = round(percent / 10**sf)
    return [raw, 0, revert_seconds, 0, 1 if enabled else 0]


def encode_feed_in(enabled: bool, revert_seconds: int) -> list[int]:
    """Registerwerte Conn_WinTms, Conn_RvrtTms, Conn (0 = Standby, 1 = Einspeisen).

    Beim Wiedereinschalten wird keine Rückfallzeit gesetzt (Normalbetrieb).
    """
    return [0, 0 if enabled else revert_seconds, 1 if enabled else 0]


# --- Speichersteuerung (Modell 124, schreibend) -------------------------------


def encode_percent(
    percent: float, sf: int | None, *, minimum: float, maximum: float, name: str
) -> int:
    """Prozentwert als Registerwert (uint16 bzw. int16 im Zweierkomplement)."""
    if not minimum <= percent <= maximum:
        raise ValueError(f"{name} {percent} % außerhalb {minimum:g}–{maximum:g} %")
    if sf is None:
        raise ValueError(f"Skalierungsfaktor für {name} nicht verfügbar")
    return round(percent / 10**sf) & 0xFFFF


def check_storage_window(
    mode: int, charge_limit: float | None, discharge_limit: float | None
) -> None:
    """Ungültiges Leistungsfenster vorab ablehnen.

    Sind beide Grenzen aktiv (StorCtl_Mod = 3), muss −InWRte ≤ OutWRte gelten,
    sonst antwortet das Gerät mit Exception 3 (Registerkarte storage_124).
    Beispiel ungültig: Ladegrenze −50 % und Entladegrenze −60 %.
    """
    if mode != (STOR_BIT_CHARGE | STOR_BIT_DISCHARGE):
        return
    if charge_limit is None or discharge_limit is None:
        return
    if -charge_limit > discharge_limit:
        raise ValueError(
            f"Ladegrenze {charge_limit:g} % und Entladegrenze {discharge_limit:g} % "
            "ergeben kein gültiges Leistungsfenster (beide aktiv: "
            "−Ladegrenze darf nicht größer als die Entladegrenze sein)"
        )


# --- Speichermodus (Auswahl aus fertigen Leistungsfenstern) -----------------
#
# Jeder Modus ist eine feste Kombination aus Ladegrenze (InWRte), Entladegrenze
# (OutWRte) und StorCtl_Mod, abgeleitet aus den Beispielen "Leistungsfenster-
# Vorgaben" im Fronius-Modbus-Handbuch (GEN24 und Datamanager). Negative Leistung
# bedeutet Laden, positive Entladen. "custom" steht für alles, was von Hand
# anders eingestellt wurde, und lässt sich nicht auswählen.

STORAGE_MODE_AUTO = "auto"
STORAGE_MODE_CHARGE_ONLY = "charge_only"
STORAGE_MODE_DISCHARGE_ONLY = "discharge_only"
STORAGE_MODE_HOLD = "hold"
STORAGE_MODE_FORCED_CHARGE = "forced_charge"
STORAGE_MODE_FORCED_DISCHARGE = "forced_discharge"
STORAGE_MODE_CUSTOM = "custom"
STORAGE_MODES: tuple[str, ...] = (
    STORAGE_MODE_AUTO,
    STORAGE_MODE_CHARGE_ONLY,
    STORAGE_MODE_DISCHARGE_ONLY,
    STORAGE_MODE_HOLD,
    STORAGE_MODE_FORCED_CHARGE,
    STORAGE_MODE_FORCED_DISCHARGE,
    STORAGE_MODE_CUSTOM,
)
STORAGE_FORCED_MODES = (STORAGE_MODE_FORCED_CHARGE, STORAGE_MODE_FORCED_DISCHARGE)
# Toleranz beim Wiedererkennen: Prozentwerte haben 2 Nachkommastellen (SF −2)
_MODE_TOLERANCE = 0.015


def storage_mode_window(mode: str, percent: float = 0.0) -> tuple[float, float, bool, bool]:
    """Ladegrenze, Entladegrenze, Ladegrenze aktiv, Entladegrenze aktiv eines Modus.

    `percent`: Leistung der Zwangsmodi in % von WChaMax (0–100).
    - auto: keine Grenzen (beide 100 %, inaktiv)
    - charge_only: Entladegrenze 0 % aktiv → Fenster [−WChaMax, 0] (Beispiel 1)
    - discharge_only: Ladegrenze 0 % aktiv → Fenster [0, WChaMax] (Beispiel 2)
    - hold: beide 0 % aktiv → Fenster [0, 0] (Beispiel 3)
    - forced_charge: Ladegrenze P, Entladegrenze −P → genau P laden (wie Beispiel 5)
    - forced_discharge: Ladegrenze −P, Entladegrenze P → genau P entladen (Beispiel 6)
    """
    if not 0 <= percent <= 100:
        raise ValueError(f"Leistung {percent:g} % außerhalb 0–100 %")
    if mode == STORAGE_MODE_AUTO:
        return 100.0, 100.0, False, False
    if mode == STORAGE_MODE_CHARGE_ONLY:
        return 100.0, 0.0, False, True
    if mode == STORAGE_MODE_DISCHARGE_ONLY:
        return 0.0, 100.0, True, False
    if mode == STORAGE_MODE_HOLD:
        return 0.0, 0.0, True, True
    if mode == STORAGE_MODE_FORCED_CHARGE:
        return percent, -percent, True, True
    if mode == STORAGE_MODE_FORCED_DISCHARGE:
        return -percent, percent, True, True
    raise ValueError(f"Speichermodus {mode!r} lässt sich nicht einstellen")


def detect_storage_mode(
    charge_active: bool | None,
    discharge_active: bool | None,
    charge_limit: float | None,
    discharge_limit: float | None,
) -> str | None:
    """Speichermodus aus den gelesenen Registern ableiten (None = unbekannt)."""
    if charge_active is None or discharge_active is None:
        return None
    if not charge_active and not discharge_active:
        return STORAGE_MODE_AUTO
    if charge_limit is None or discharge_limit is None:
        return None

    def near(a: float, b: float) -> bool:
        return abs(a - b) <= _MODE_TOLERANCE

    if charge_active and discharge_active:
        if near(charge_limit, 0) and near(discharge_limit, 0):
            return STORAGE_MODE_HOLD
        if near(charge_limit, -discharge_limit):
            return (
                STORAGE_MODE_FORCED_CHARGE
                if charge_limit > 0
                else STORAGE_MODE_FORCED_DISCHARGE
            )
        return STORAGE_MODE_CUSTOM
    if discharge_active and near(discharge_limit, 0):
        return STORAGE_MODE_CHARGE_ONLY
    if charge_active and near(charge_limit, 0):
        return STORAGE_MODE_DISCHARGE_ONLY
    return STORAGE_MODE_CUSTOM


def watts_to_percent(watts: float, max_power: float) -> float:
    """Leistung in W in % von WChaMax umrechnen (auf 2 Nachkommastellen)."""
    if max_power <= 0:
        raise ValueError("Speicher-Nennleistung (WChaMax) unbekannt")
    return round(watts / max_power * 100, 2)
