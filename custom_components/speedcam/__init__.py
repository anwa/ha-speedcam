"""A speedcam that measures passing cars, read over HTTP."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .client import (
    InvalidTokenError,
    NotSupportedError,
    SpeedcamClient,
    SpeedcamError,
    UnsupportedVersionError,
)
from .const import DOMAIN
from .coordinator import SpeedcamConfigEntry, SpeedcamCoordinator
from .services import async_setup_services
from .statistics import StatisticsCoordinator, statistics_store

LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.IMAGE, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SpeedcamConfigEntry) -> bool:
    """Set up one speedcam."""
    client = SpeedcamClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.data[CONF_TOKEN],
    )
    try:
        state = await client.async_state()
    except InvalidTokenError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        ) from err
    except UnsupportedVersionError as err:
        # Trying again helps once the speedcam was updated.
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="unsupported_version",
            translation_placeholders={"version": err.version},
        ) from err
    except SpeedcamError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err
    # Never mix the history of two speedcams.
    if state.instance_id != entry.unique_id:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="wrong_speedcam"
        )

    coordinator = SpeedcamCoordinator(hass, entry, client, state)
    try:
        # Ask for nothing, just to see whether this version knows the question.
        await client.async_cars(state.last_id)
    except NotSupportedError:
        LOGGER.info("The speedcam is older than 0.8.0, there are no counters")
    except SpeedcamError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err
    else:
        statistics = StatisticsCoordinator(hass, entry, coordinator)
        await statistics.async_config_entry_first_refresh()
        coordinator.statistics = statistics
        entry.async_on_unload(coordinator.async_add_listener(statistics.async_check))

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SpeedcamConfigEntry) -> bool:
    """Unload a speedcam."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and (statistics := entry.runtime_data.statistics):
        await statistics.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SpeedcamConfigEntry) -> None:
    """Delete the counters of a removed speedcam."""
    await statistics_store(hass, entry.entry_id).async_remove()
