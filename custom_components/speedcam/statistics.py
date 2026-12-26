"""Counters that never start again, and the values only the speedcam can work out."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import Car, SpeedcamError, UnexpectedAnswerError
from .const import DIRECTIONS, DOMAIN, MAX_FAILED_POLLS, SPEED_CLASSES

if TYPE_CHECKING:
    from .coordinator import SpeedcamConfigEntry, SpeedcamCoordinator

_LOGGER = logging.getLogger(__name__)

STATISTICS_INTERVAL = timedelta(minutes=5)
SAVE_DELAY = 30
STORAGE_VERSION = 1


@dataclass(slots=True)
class Totals:
    """Everything counted so far, and the last car that is included."""

    last_id: int = 0
    count: int = 0
    over_limit: int = 0
    directions: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(DIRECTIONS, 0)
    )
    classes: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(SPEED_CLASSES, 0)
    )
    # In tenths of km/h: whole numbers add up without rounding errors.
    speed_sum: int = 0
    direction_speed_sums: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(DIRECTIONS, 0)
    )
    calibration: int | None = None

    def add(self, cars: Iterable[Car], limit: float | None) -> None:
        """Count some cars."""
        for car in cars:
            self.last_id = car.id
            self.calibration = car.calibration
            self.count += 1
            known_direction = car.direction in DIRECTIONS
            if known_direction:
                self.directions[car.direction] += 1
            if car.speed_kmh is None:
                continue
            tenths = round(car.speed_kmh * 10)
            self.speed_sum += tenths
            if known_direction:
                self.direction_speed_sums[car.direction] += tenths
            if limit and car.speed_kmh > limit:
                self.over_limit += 1
            for key, (low, high) in SPEED_CLASSES.items():
                if low <= car.speed_kmh < high:
                    self.classes[key] += 1


@dataclass(frozen=True, slots=True)
class Period:
    """The current month or year."""

    v85_kmh: float | None
    calibrations: tuple[int, ...]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Period:
        """Read the only entry of an answer."""
        try:
            [entry] = data["entries"]
            return cls(entry["v85_kmh"], tuple(entry["calibrations"]))
        except (KeyError, TypeError, ValueError) as err:
            raise UnexpectedAnswerError(f"{type(err).__name__}: {err}") from err


@dataclass(frozen=True, slots=True)
class Statistics:
    """What the sensors show."""

    totals: Totals
    has_limit: bool
    month: Period
    year: Period
    measured_seconds: int | None


class StatisticsCoordinator(DataUpdateCoordinator[Statistics]):
    """Count every car of the speedcam exactly once.

    The counters are stored together with the ID of the last car they include.
    After a restart, an outage or a crash they go on from there, so no car is
    lost or counted twice.
    """

    config_entry: SpeedcamConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SpeedcamConfigEntry,
        speedcam: SpeedcamCoordinator,
    ) -> None:
        """Set up the counters."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} statistics",
            update_interval=STATISTICS_INTERVAL,
        )
        self._speedcam = speedcam
        self._store = statistics_store(hass, entry.entry_id)
        self._totals = Totals()
        self._failed = 0

    async def _async_setup(self) -> None:
        """Go on with the stored counters."""
        if stored := await self._store.async_load():
            self._totals = Totals(**stored)

    @callback
    def async_check(self) -> None:
        """Count at once when the speedcam reports a new car."""
        if self._speedcam.data.last_id != self._totals.last_id:
            self.config_entry.async_create_task(
                self.hass, self.async_request_refresh(), "speedcam statistics"
            )

    async def async_save(self) -> None:
        """Store the counters now."""
        await self._store.async_save(asdict(self._totals))

    async def _async_update_data(self) -> Statistics:
        """Read new cars and the values of the current month and year."""
        try:
            await self._async_count()
            statistics = await self._async_periods()
        except SpeedcamError as err:
            self._failed += 1
            if self.data is None or self._failed >= MAX_FAILED_POLLS:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"error": str(err)},
                ) from err
            return self.data
        self._failed = 0
        return statistics

    async def _async_count(self) -> None:
        """Add the cars that are not counted yet, page by page."""
        totals = self._totals
        limit = self._speedcam.data.speed_limit_kmh
        while True:
            last_id, cars = await self._speedcam.client.async_cars(totals.last_id)
            new = [car for car in cars if car.id > totals.last_id]
            if not new:
                break
            totals.add(new, limit)
            self._store.async_delay_save(lambda: asdict(totals), SAVE_DELAY)
        # Either the rest of the IDs belongs to unreadable cars, or the speedcam
        # was reset and its IDs start again. The counters just go on.
        if last_id != totals.last_id:
            totals.last_id = last_id
            self._store.async_delay_save(lambda: asdict(totals), SAVE_DELAY)

    async def _async_periods(self) -> Statistics:
        """Ask for what cannot be added up from single cars."""
        client = self._speedcam.client
        day = self._speedcam.data.today.date
        month = dt_util.start_of_local_day(day.replace(day=1))
        next_month = dt_util.start_of_local_day(
            (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        )
        year = dt_util.start_of_local_day(day.replace(month=1, day=1))
        next_year = dt_util.start_of_local_day(
            day.replace(year=day.year + 1, month=1, day=1)
        )
        this_month = await client.async_statistics("month", month, next_month)
        this_year = await client.async_statistics("year", year, next_year)
        measured = None
        if measured_from := this_year.get("measured_from"):
            # The time is only known from this moment on.
            answer = await client.async_statistics(
                "year", datetime.fromisoformat(measured_from), next_year
            )
            seconds = [entry["measured_seconds"] for entry in answer["entries"]]
            measured = None if None in seconds else sum(seconds)
        return Statistics(
            self._totals,
            bool(self._speedcam.data.speed_limit_kmh),
            Period.from_json(this_month),
            Period.from_json(this_year),
            measured,
        )


def statistics_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return where the counters of a speedcam are kept."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")
