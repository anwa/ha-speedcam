"""Common base of all entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

from .const import DOMAIN
from .coordinator import SpeedcamCoordinator


class SpeedcamEntity[C: DataUpdateCoordinator = SpeedcamCoordinator](
    CoordinatorEntity[C]
):
    """Something the speedcam reports."""

    _attr_has_entity_name = True

    def __init__(
        self,
        speedcam: SpeedcamCoordinator,
        description: EntityDescription,
        coordinator: C | None = None,
    ) -> None:
        """Set up the entity. Its values may come from another coordinator."""
        super().__init__(coordinator or speedcam)
        self.entity_description = description
        state = speedcam.data
        self._attr_unique_id = f"{state.instance_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, state.instance_id)},
            name=speedcam.config_entry.title,
            model="Speedcam",
            sw_version=state.version,
        )
