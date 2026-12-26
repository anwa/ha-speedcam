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
from homeassistant.const import EntityCategory, UnitOfSpeed, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .client import Day, State
from .const import DIRECTIONS, SPEED_CLASSES
from .coordinator import SpeedcamConfigEntry
from .entity import SpeedcamEntity
from .statistics import Period, Statistics, StatisticsCoordinator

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


@dataclass(frozen=True, kw_only=True)
class StatisticsSensorDescription(SensorEntityDescription):
    """A sensor of the statistics and where its value comes from."""

    value: Callable[[Statistics], Value]
    period: Callable[[Statistics], Period] | None = None


def _total(
    key: str, value: Callable[[Statistics], Value], unit: str | None = None
) -> StatisticsSensorDescription:
    """Return a counter that never starts again."""
    return StatisticsSensorDescription(
        key=f"{key}_total",
        translation_key=f"{key}_total",
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=0,
        value=value,
    )


def _v85(
    key: str, period: Callable[[Statistics], Period]
) -> StatisticsSensorDescription:
    return StatisticsSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda data: period(data).v85_kmh,
        period=period,
    )


KMH = UnitOfSpeed.KILOMETERS_PER_HOUR

STATISTICS_SENSORS: tuple[StatisticsSensorDescription, ...] = (
    _total("count", lambda data: data.totals.count),
    _total(
        "over_limit",
        lambda data: data.totals.over_limit if data.has_limit else None,
    ),
    *(
        _total(key, lambda data, key=key: data.totals.directions[key])
        for key in DIRECTIONS
    ),
    *(
        _total(f"speed_{key}", lambda data, key=key: data.totals.classes[key])
        for key in SPEED_CLASSES
    ),
    # Divided by the number of cars, their increase in any time is the exact
    # average speed of that time.
    _total("speed_sum", lambda data: data.totals.speed_sum / 10, KMH),
    *(
        _total(
            f"speed_sum_{key}",
            lambda data, key=key: data.totals.direction_speed_sums[key] / 10,
            KMH,
        )
        for key in DIRECTIONS
    ),
    StatisticsSensorDescription(
        key="measured_total",
        translation_key="measured_total",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        value=lambda data: data.measured_seconds,
    ),
    _v85("v85_month", lambda data: data.month),
    _v85("v85_year", lambda data: data.year),
    StatisticsSensorDescription(
        key="calibration",
        translation_key="calibration",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.totals.calibration,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpeedcamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add all sensors."""
    speedcam = entry.runtime_data
    async_add_entities(SpeedcamSensor(speedcam, description) for description in SENSORS)
    if statistics := speedcam.statistics:
        async_add_entities(
            StatisticsSensor(speedcam, description, statistics)
            for description in STATISTICS_SENSORS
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


class StatisticsSensor(SpeedcamEntity[StatisticsCoordinator], SensorEntity):
    """One value of the statistics."""

    entity_description: StatisticsSensorDescription

    @property
    def native_value(self) -> Value:
        """Return the last value read."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, list[int]] | None:
        """Show which calibrations a value mixes."""
        if (period := self.entity_description.period) is None:
            return None
        return {"calibrations": list(period(self.coordinator.data).calibrations)}
