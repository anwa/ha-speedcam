"""Set up a speedcam in the UI."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import (
    InvalidTokenError,
    SpeedcamClient,
    SpeedcamError,
    State,
    UnexpectedAnswerError,
    UnsupportedVersionError,
)
from .const import (
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _whole_number(minimum: int, maximum: int, unit: str | None = None) -> probatio.All:
    config = NumberSelectorConfig(
        min=minimum, max=maximum, step=1, mode=NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return probatio.All(NumberSelector(config), probatio.Coerce(int))


def _connection_schema(
    defaults: Mapping[str, Any], token: probatio.Marker
) -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): (
                TextSelector()
            ),
            probatio.Required(
                CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)
            ): _whole_number(1, 65535),
            token: TOKEN_SELECTOR,
        }
    )


async def _async_probe(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[State | None, dict[str, str], dict[str, str]]:
    """Return the speedcam behind these settings, or errors and their details."""
    client = SpeedcamClient(
        async_get_clientsession(hass),
        data[CONF_HOST],
        data[CONF_PORT],
        data[CONF_TOKEN],
    )
    try:
        return await client.async_state(), {}, {}
    except InvalidTokenError:
        return None, {"base": "invalid_auth"}, {}
    except UnsupportedVersionError as err:
        return None, {"base": "unsupported_version"}, {"version": err.version}
    except UnexpectedAnswerError:
        return None, {"base": "not_speedcam"}, {}
    except SpeedcamError:
        return None, {"base": "cannot_connect"}, {}


class SpeedcamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add or change a speedcam."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return SpeedcamOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a speedcam."""
        errors: dict[str, str] = {}
        details: dict[str, str] = {}
        if user_input is not None:
            data = {
                **user_input,
                CONF_HOST: user_input[CONF_HOST].strip(),
                CONF_TOKEN: user_input[CONF_TOKEN].strip(),
            }
            state, errors, details = await _async_probe(self.hass, data)
            if state:
                await self.async_set_unique_id(state.instance_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Speedcam", data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=_connection_schema(
                user_input or {}, probatio.Required(CONF_TOKEN)
            ),
            errors=errors,
            description_placeholders=details,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change how a speedcam is reached. The stored token is never shown."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        details: dict[str, str] = {}
        if user_input is not None:
            data = {
                **user_input,
                CONF_HOST: user_input[CONF_HOST].strip(),
                CONF_TOKEN: user_input.get(CONF_TOKEN, "").strip()
                or entry.data[CONF_TOKEN],
            }
            state, errors, details = await _async_probe(self.hass, data)
            if state:
                await self.async_set_unique_id(state.instance_id)
                self._abort_if_unique_id_mismatch(reason="wrong_speedcam")
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(
                user_input or entry.data, probatio.Optional(CONF_TOKEN)
            ),
            errors=errors,
            description_placeholders=details,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start over after the speedcam rejected the token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        details: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_TOKEN: user_input[CONF_TOKEN].strip()}
            state, errors, details = await _async_probe(self.hass, data)
            if state:
                await self.async_set_unique_id(state.instance_id)
                self._abort_if_unique_id_mismatch(reason="wrong_speedcam")
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_TOKEN): TOKEN_SELECTOR}
            ),
            errors=errors,
            description_placeholders=details,
        )


class SpeedcamOptionsFlow(OptionsFlowWithReload):
    """Change how often the speedcam is read."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the interval."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_SCAN_INTERVAL, default=current): (
                        _whole_number(MIN_SCAN_INTERVAL, MAX_SCAN_INTERVAL, "s")
                    )
                }
            ),
        )
