"""Common base of all entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SpeedcamCoordinator


class SpeedcamEntity(CoordinatorEntity[SpeedcamCoordinator]):
    """Something the speedcam reports."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SpeedcamCoordinator, description: EntityDescription
    ) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        state = coordinator.data
        self._attr_unique_id = f"{state.instance_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, state.instance_id)},
            name=coordinator.config_entry.title,
            model="Speedcam",
            sw_version=state.version,
        )
