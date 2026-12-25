"""Select-Plattform: Speichermodus (nur mit "Steuerung erlauben" und Speicher)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import sunspec
from .const import DOMAIN
from .coordinator import FroniusConfigEntry, FroniusCoordinator
from .entity import FroniusEntity, async_write, remove_stale_controls

PARALLEL_UPDATES = 1

BATTERY_MODE = SelectEntityDescription(
    key="battery_mode",
    translation_key="battery_mode",
    options=list(sunspec.STORAGE_MODES),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FroniusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    if coordinator.storage_control_allowed:
        entities.append(FroniusBatteryModeSelect(coordinator, BATTERY_MODE))
    remove_stale_controls(hass, coordinator, "select", entities)
    async_add_entities(entities)


class FroniusBatteryModeSelect(FroniusEntity, SelectEntity):
    """Fertige Leistungsfenster des Speichers (setzt Lade-/Entladegrenzen samt Schaltern).

    Der angezeigte Modus wird aus den gelesenen Registern erkannt; "Eigene
    Grenzen" erscheint, wenn die Grenzen von Hand anders eingestellt sind.
    Die Leistung der Zwangsmodi kommt aus der Number-Entität
    "Batterie-Zwangsleistung".
    """

    def __init__(
        self, coordinator: FroniusCoordinator, description: SelectEntityDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        # verfügbar, sobald die Speicherwerte gelesen sind
        self._data_key = "battery_charge_limit_active"

    @property
    def current_option(self) -> str | None:
        return self.coordinator.battery_mode

    async def async_select_option(self, option: str) -> None:
        if option == sunspec.STORAGE_MODE_CUSTOM:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="battery_mode_custom",
            )
        coordinator = self.coordinator
        await async_write(coordinator, coordinator.async_set_battery_mode(option))
