"""Whether the speedcam sees anything."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SpeedcamConfigEntry
from .entity import SpeedcamEntity

# The coordinator does all the reading.
PARALLEL_UPDATES = 0

CAMERA = BinarySensorEntityDescription(
    key="camera_connected",
    translation_key="camera_connected",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpeedcamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the connection of the camera."""
    async_add_entities([SpeedcamCameraSensor(entry.runtime_data, CAMERA)])


class SpeedcamCameraSensor(SpeedcamEntity, BinarySensorEntity):
    """The connection between speedcam and camera."""

    @property
    def is_on(self) -> bool | None:
        """Return whether pictures arrive."""
        return self.coordinator.data.camera_connected
