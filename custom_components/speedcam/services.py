"""Actions that return the evaluations of the speedcam."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import probatio

from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_get_config_entry
from homeassistant.util import dt as dt_util

from .client import MAX_PAGE, InvalidQueryError, NotSupportedError, SpeedcamError
from .const import DOMAIN

PERIODS = ("hour", "day", "month", "year")

_ENTRY = {probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}
_RANGE = {
    **_ENTRY,
    probatio.Required("start"): cv.datetime,
    probatio.Required("end"): cv.datetime,
}
SCHEMAS = {
    "get_statistics": probatio.Schema(
        {**_RANGE, probatio.Required("period"): probatio.In(PERIODS)}
    ),
    "get_profile": probatio.Schema(_RANGE),
    "get_cars": probatio.Schema(
        {
            **_ENTRY,
            probatio.Optional("after", default=0): cv.positive_int,
            probatio.Optional("limit", default=MAX_PAGE): probatio.All(
                probatio.Coerce(int), probatio.Range(min=1, max=MAX_PAGE)
            ),
        }
    ),
}


def _moment(value: datetime) -> str:
    """Return a time with time zone. Without one, local time is meant."""
    return dt_util.as_local(value).isoformat()


def _request(call: ServiceCall) -> tuple[str, dict[str, Any]]:
    """Return path and query of an action."""
    data = call.data
    if call.service == "get_cars":
        return "cars", {"after": data["after"], "limit": data["limit"]}
    query = {"from": _moment(data["start"]), "to": _moment(data["end"])}
    if call.service == "get_profile":
        return "statistics/profile", query
    return "statistics", {"period": data["period"], **query}


async def _async_answer(call: ServiceCall) -> ServiceResponse:
    """Pass a question on to the speedcam."""
    entry = async_get_config_entry(
        call.hass, DOMAIN, call.data.get(ATTR_CONFIG_ENTRY_ID)
    )
    path, query = _request(call)
    try:
        return await entry.runtime_data.client.async_json(path, query)
    except NotSupportedError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="not_supported"
        ) from err
    except InvalidQueryError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_query",
            translation_placeholders={"error": str(err)},
        ) from err
    except SpeedcamError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    for name, schema in SCHEMAS.items():
        hass.services.async_register(
            DOMAIN,
            name,
            _async_answer,
            schema=schema,
            supports_response=SupportsResponse.ONLY,
        )
