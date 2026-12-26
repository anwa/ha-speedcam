"""Poll one speedcam."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import (
    Car,
    InvalidTokenError,
    SpeedcamClient,
    SpeedcamError,
    State,
    UnsupportedVersionError,
)
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, MAX_EVENT_AGE, MAX_FAILED_POLLS
from .statistics import StatisticsCoordinator

_LOGGER = logging.getLogger(__name__)

type SpeedcamConfigEntry = ConfigEntry[SpeedcamCoordinator]


class SpeedcamCoordinator(DataUpdateCoordinator[State]):
    """Read the state and find the cars that were not there before."""

    config_entry: SpeedcamConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SpeedcamConfigEntry,
        client: SpeedcamClient,
        state: State,
    ) -> None:
        """Start from a first state. Its cars are old and never reported."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client
        # Missing if the speedcam is older than 0.8.0.
        self.statistics: StatisticsCoordinator | None = None
        self.data = state
        self.new_cars: tuple[Car, ...] = ()
        self.failed_polls = 0
        self._known_id = state.last_id

    async def _async_update_data(self) -> State:
        """Read the speedcam, riding out a few failed polls on the last values."""
        self.new_cars = ()
        try:
            state, cars = await self._async_read()
        except InvalidTokenError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except UnsupportedVersionError as err:
            # Setting up again shows the reason in the UI.
            self._reload()
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="unsupported_version",
                translation_placeholders={"version": err.version},
            ) from err
        except SpeedcamError as err:
            self.failed_polls += 1
            if self.failed_polls >= MAX_FAILED_POLLS:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"error": str(err)},
                ) from err
            _LOGGER.debug("Failed poll %d: %s", self.failed_polls, err)
            return self.data

        self.failed_polls = 0
        if state.instance_id != self.config_entry.unique_id:
            self._reload()
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="wrong_speedcam"
            )
        if state.last_id < self._known_id:
            _LOGGER.info("The speedcam was reset, its car IDs start again")
            cars = []
        self._known_id = state.last_id
        oldest = dt_util.utcnow() - MAX_EVENT_AGE
        self.new_cars = tuple(car for car in cars if car.time >= oldest)
        if skipped := len(cars) - len(self.new_cars):
            _LOGGER.debug("Skipped %d old cars", skipped)
        if state.version != self.data.version:
            self._update_device(state)
            if self.statistics is None:
                # The new version may offer the statistics.
                self._reload()
        return state

    async def _async_read(self) -> tuple[State, list[Car]]:
        """Return the state and every car after the last known one.

        An answer holds a limited number of cars, so ask until none is left.
        Nothing is kept if this fails half way: the next poll starts over.
        """
        after = self._known_id
        cars: list[Car] = []
        while True:
            state = await self.client.async_state(after)
            new = [car for car in state.cars if car.id > after]
            cars += new
            # Without new cars the rest of the IDs belongs to unreadable ones.
            if not new or new[-1].id >= state.last_id:
                return state, cars
            after = new[-1].id

    def _reload(self) -> None:
        """Set up this entry again."""
        self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    def _update_device(self, state: State) -> None:
        """Show the new version after an update of the speedcam."""
        registry = dr.async_get(self.hass)
        if device := registry.async_get_device_by_identifier(
            (DOMAIN, state.instance_id), self.config_entry.entry_id
        ):
            registry.async_update_device(device.id, sw_version=state.version)
