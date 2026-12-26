"""Passing cars, as an event entity."""

from __future__ import annotations

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DIRECTIONS, UNKNOWN_DIRECTION
from .coordinator import SpeedcamConfigEntry
from .entity import SpeedcamEntity

# The coordinator does all the reading.
PARALLEL_UPDATES = 0

CAR_DETECTED = EventEntityDescription(
    key="car_detected",
    translation_key="car_detected",
    event_types=[*DIRECTIONS, UNKNOWN_DIRECTION],
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpeedcamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the event entity."""
    async_add_entities([SpeedcamCarEvent(entry.runtime_data, CAR_DETECTED)])


class SpeedcamCarEvent(SpeedcamEntity, EventEntity):
    """One event per car."""

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write one state per car, so that automations see each of them."""
        cars = self.coordinator.new_cars
        state = self.hass.states.get(self.entity_id)
        if not cars or (state and state.state == STATE_UNAVAILABLE):
            # Triggers ignore a change from "unavailable", so after an outage the
            # entity has to come back before the first car.
            self.async_write_ha_state()
        for car in cars:
            self._trigger_event(
                car.direction if car.direction in DIRECTIONS else UNKNOWN_DIRECTION,
                {
                    "speed_kmh": car.speed_kmh,
                    "time": car.time.isoformat(),
                    "car_id": car.id,
                },
            )
            self.async_write_ha_state()
