"""Data to attach to a bug report, without token, address and instance ID."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import SpeedcamConfigEntry

TO_REDACT = {CONF_HOST, CONF_TOKEN, "instance_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SpeedcamConfigEntry
) -> dict[str, Any]:
    """Return settings and the last values."""
    coordinator = entry.runtime_data
    return {
        "data": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "failed_polls": coordinator.failed_polls,
        "statistics": (
            asdict(coordinator.statistics.data) if coordinator.statistics else None
        ),
        "state": async_redact_data(asdict(coordinator.data), TO_REDACT),
    }
