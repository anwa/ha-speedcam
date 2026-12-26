"""Pictures of the last and the fastest car."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import Car, SpeedcamError, State
from .coordinator import SpeedcamConfigEntry, SpeedcamCoordinator
from .entity import SpeedcamEntity

_LOGGER = logging.getLogger(__name__)

# Pictures are loaded when they are looked at, not by polling.
PARALLEL_UPDATES = 0

IMAGES: dict[str, Callable[[State], Car | None]] = {
    "last_car": lambda state: state.last_car,
    "fastest_today": lambda state: state.today.fastest,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpeedcamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the pictures."""
    async_add_entities(SpeedcamImage(hass, entry.runtime_data, key) for key in IMAGES)


class SpeedcamImage(SpeedcamEntity, ImageEntity):
    """The picture of a car. Its state is the time the car passed."""

    _attr_content_type = "image/jpeg"

    def __init__(
        self, hass: HomeAssistant, coordinator: SpeedcamCoordinator, key: str
    ) -> None:
        """Set up the picture."""
        SpeedcamEntity.__init__(
            self, coordinator, ImageEntityDescription(key=key, translation_key=key)
        )
        ImageEntity.__init__(self, hass)
        self._find_car = IMAGES[key]
        self._car: Car | None = None
        self._picture: bytes | None = None
        self._loading = asyncio.Lock()
        self._show(self._find_car(coordinator.data))

    @callback
    def _handle_coordinator_update(self) -> None:
        """Forget the picture when another car takes its place."""
        self._show(self._find_car(self.coordinator.data))
        super()._handle_coordinator_update()

    def _show(self, car: Car | None) -> None:
        """Switch to a car, or to no picture at all."""
        if car == self._car:
            return
        old, self._car = self._car, car
        if car and old and car.time == old.time:
            if car.id == old.id and self._picture:
                # The speedcam deleted the file, but the picture is still here.
                return
            # The state stays the same, so the address of the picture has to change.
            self.async_update_token()
        self._picture = None
        self._attr_image_last_updated = car.time if car and car.has_image else None

    async def async_image(self) -> bytes | None:
        """Return the picture, loading it once per car when it is first needed."""
        async with self._loading:
            car = self._car
            if self._picture or not car or self.image_last_updated is None:
                return self._picture
            try:
                picture = await self.coordinator.client.async_image(car.id)
            except SpeedcamError as err:
                _LOGGER.debug("No picture of car %d: %s", car.id, err)
                return None
            if car is not self._car:
                # Another car came in the meantime. Do not keep the old picture.
                return picture
            self._picture = picture
            if picture is None:
                self._attr_image_last_updated = None
                self.async_write_ha_state()
            return picture
