"""A speedcam that measures passing cars, read over HTTP."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import (
    InvalidTokenError,
    SpeedcamClient,
    SpeedcamError,
    UnsupportedVersionError,
)
from .const import DOMAIN
from .coordinator import SpeedcamConfigEntry, SpeedcamCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.IMAGE, Platform.SENSOR]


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

    entry.runtime_data = SpeedcamCoordinator(hass, entry, client, state)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SpeedcamConfigEntry) -> bool:
    """Unload a speedcam."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
