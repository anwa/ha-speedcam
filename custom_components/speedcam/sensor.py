"""Numbers of the speedcam."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .client import Day, State
from .const import DIRECTIONS
from .coordinator import SpeedcamConfigEntry
from .entity import SpeedcamEntity

# The coordinator does all the reading.
PARALLEL_UPDATES = 0

type Value = datetime | float | str | None


@dataclass(frozen=True, kw_only=True)
class SpeedcamSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[State], Value]


def _speed(
    key: str, value: Callable[[State], Value], enabled: bool = True
) -> SpeedcamSensorDescription:
    return SpeedcamSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=enabled,
        value=value,
    )


def _day(
    name: str,
    day: Callable[[State], Day],
    count_class: SensorStateClass,
    enabled: bool,
) -> tuple[SpeedcamSensorDescription, ...]:
    """Return the sensors of one day."""

    def count(
        key: str, value: Callable[[State], Value], enabled: bool = enabled
    ) -> SpeedcamSensorDescription:
        return SpeedcamSensorDescription(
            key=f"{key}_{name}",
            translation_key=f"{key}_{name}",
            state_class=count_class,
            suggested_display_precision=0,
            entity_registry_enabled_default=enabled,
            value=value,
        )

    def maximum(state: State) -> Value:
        fastest = day(state).fastest
        return fastest.speed_kmh if fastest else None

    return (
        count("count", lambda state: day(state).count),
        count("over_limit", lambda state: day(state).over_limit),
        count("to_left", lambda state: day(state).by_direction.get("to_left"), False),
        count("to_right", lambda state: day(state).by_direction.get("to_right"), False),
        _speed(f"average_{name}", lambda state: day(state).average_kmh, enabled),
        _speed(f"v85_{name}", lambda state: day(state).v85_kmh, enabled),
        _speed(f"maximum_{name}", maximum, enabled),
    )


def _last_speed(state: State) -> Value:
    return state.last_car.speed_kmh if state.last_car else None


def _last_direction(state: State) -> Value:
    direction = state.last_car.direction if state.last_car else None
    return direction if direction in DIRECTIONS else None


def _last_time(state: State) -> Value:
    return state.last_car.time if state.last_car else None


SENSORS: tuple[SpeedcamSensorDescription, ...] = (
    _speed("last_speed", _last_speed),
    SpeedcamSensorDescription(
        key="last_direction",
        translation_key="last_direction",
        device_class=SensorDeviceClass.ENUM,
        options=list(DIRECTIONS),
        value=_last_direction,
    ),
    SpeedcamSensorDescription(
        key="last_time",
        translation_key="last_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_last_time,
    ),
    # The counts of today are totals that start again every day, see last_reset.
    *_day("today", lambda state: state.today, SensorStateClass.TOTAL, True),
    # The values of yesterday stay the same all day, so their daily mean in the
    # long-term statistics is the final value of the day before.
    *_day(
        "yesterday", lambda state: state.yesterday, SensorStateClass.MEASUREMENT, False
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpeedcamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add all sensors."""
    async_add_entities(
        SpeedcamSensor(entry.runtime_data, description) for description in SENSORS
    )


class SpeedcamSensor(SpeedcamEntity, SensorEntity):
    """One value of the speedcam."""

    entity_description: SpeedcamSensorDescription

    @property
    def native_value(self) -> Value:
        """Return the last value read."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def last_reset(self) -> datetime | None:
        """Return the start of the day for the counts of today.

        This keeps the statistics right around midnight. A drop alone would go
        unnoticed if Home Assistant was away until the new count was higher.
        """
        if self.entity_description.state_class is not SensorStateClass.TOTAL:
            return None
        return dt_util.start_of_local_day(self.coordinator.data.today.date)
