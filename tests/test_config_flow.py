"""Setting up, changing and repairing the connection."""

import json
import logging
from pathlib import Path

import probatio
import pytest

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntryState,
)

from .conftest import (
    INSTANCE,
    ROOT,
    TOKEN,
    add_entry,
    get_state,
    poll,
    submit,
    user_input,
)

DOMAIN = "speedcam"


async def test_every_mistake_is_named(hass, speedcam) -> None:
    """The form stays open until the settings are right."""

    async def error(**changes) -> dict:
        result = await submit(hass, user_input(speedcam, **changes))
        assert result["type"] == "form"
        return result

    assert (await error(token="wrong"))["errors"] == {"base": "invalid_auth"}
    assert (await error(token="two\nlines"))["errors"] == {"base": "cannot_connect"}
    assert (await error(host="host.invalid"))["errors"] == {"base": "cannot_connect"}
    assert (await error(host="http://x/"))["errors"] == {"base": "cannot_connect"}

    speedcam.raw = "<html>Hello</html>"
    assert (await error())["errors"] == {"base": "not_speedcam"}
    speedcam.raw = '{"api_version": 1}'
    assert (await error())["errors"] == {"base": "not_speedcam"}
    speedcam.raw = "[]"
    assert (await error())["errors"] == {"base": "not_speedcam"}
    speedcam.raw = None
    speedcam.status = 302
    assert (await error())["errors"] == {"base": "not_speedcam"}
    speedcam.status = 200
    speedcam.hang = True
    assert (await error())["errors"] == {"base": "cannot_connect"}
    speedcam.hang = False

    speedcam.api_version = 2
    result = await error()
    assert result["errors"] == {"base": "unsupported_version"}
    assert result["description_placeholders"] == {"version": "2"}
    speedcam.api_version = 1

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input(speedcam, host=" 127.0.0.1 ", token=f" {TOKEN} ")
    )
    await hass.async_block_till_done()
    assert (result["type"], result["title"]) == ("create_entry", "Speedcam")
    assert result["result"].unique_id == INSTANCE
    assert result["data"] == user_input(speedcam)

    result = await submit(hass, user_input(speedcam))
    assert (result["type"], result["reason"]) == ("abort", "already_configured")
    assert speedcam.methods == {"GET"}, "the integration must never write"


async def test_a_rejected_token_asks_for_a_new_one(hass, speedcam) -> None:
    """A changed token stops the polling and starts a new login."""
    entry = await add_entry(hass, speedcam)
    speedcam.token = "another-made-up-token"
    await poll(hass, entry)
    assert get_state(hass, "sensor", "last_speed").state == "unavailable"
    [flow] = hass.config_entries.flow.async_progress()
    assert (flow["context"]["source"], flow["step_id"]) == (
        SOURCE_REAUTH,
        "reauth_confirm",
    )

    async def answer(token: str) -> dict:
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"token": token}
        )
        await hass.async_block_till_done()
        return result

    assert (await answer("wrong"))["errors"] == {"base": "invalid_auth"}
    result = await answer("another-made-up-token")
    assert (result["type"], result["reason"]) == ("abort", "reauth_successful")
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data == user_input(speedcam, token="another-made-up-token")
    assert get_state(hass, "sensor", "last_speed").state == "38.8"


async def test_a_rejected_token_at_the_start(hass, speedcam) -> None:
    """The login also starts if the token was changed while away."""
    entry = await add_entry(hass, speedcam)
    speedcam.token = "another-made-up-token"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert len(hass.config_entries.flow.async_progress()) == 1


async def test_reconfigure(hass, speedcam) -> None:
    """The token is never shown and kept when left empty."""
    entry = await add_entry(hass, speedcam)

    async def reconfigure(**changes) -> dict:
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
        )
        for marker in flow["data_schema"].schema:
            assert TOKEN not in repr(vars(marker))
        data = user_input(speedcam, **changes)
        if data["token"] is None:
            del data["token"]
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
        await hass.async_block_till_done()
        return result

    assert (await reconfigure(token="wrong"))["errors"] == {"base": "invalid_auth"}
    result = await reconfigure(host="localhost", token=None)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == user_input(speedcam, host="localhost")
    assert entry.state is ConfigEntryState.LOADED

    speedcam.instance_id = "f" * 32
    assert (await reconfigure())["reason"] == "wrong_speedcam"


async def test_interval(hass, speedcam) -> None:
    """The interval can be set from 2 to 60 seconds."""
    entry = await add_entry(hass, speedcam)
    assert entry.runtime_data.update_interval.total_seconds() == 5
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    for wrong in (1, 61):
        with pytest.raises((probatio.Invalid, Exception), match="scan_interval"):
            await hass.config_entries.options.async_configure(
                flow["flow_id"], {"scan_interval": wrong}
            )
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"scan_interval": 60}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 60


async def test_unreachable_at_the_start(hass, speedcam) -> None:
    """Home Assistant tries again when the speedcam is away."""
    entry = await add_entry(hass, speedcam)
    await speedcam.stop()
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "cannot_connect"
    await speedcam.start()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("changes", "reason", "state"),
    [
        ({"api_version": 2}, "unsupported_version", ConfigEntryState.SETUP_RETRY),
        ({"instance_id": "f" * 32}, "wrong_speedcam", ConfigEntryState.SETUP_ERROR),
    ],
)
async def test_another_speedcam_or_version_while_running(
    hass, speedcam, changes, reason, state
) -> None:
    """The entry stops and names the reason instead of mixing up the data."""
    entry = await add_entry(hass, speedcam)
    for name, value in changes.items():
        setattr(speedcam, name, value)
    speedcam.add(99.0)
    await poll(hass, entry)
    assert entry.state is state
    assert entry.error_reason_translation_key == reason
    assert get_state(hass, "sensor", "last_speed").state == "unavailable"


async def test_the_token_stays_secret(hass, speedcam, caplog) -> None:
    """Neither the log nor the diagnostics show token, address or instance ID."""
    from custom_components.speedcam.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    caplog.set_level(logging.DEBUG)
    entry = await add_entry(hass, speedcam)
    speedcam.status = 500
    for _ in range(3):
        await poll(hass, entry)
    speedcam.status = 200
    speedcam.token = "changed"
    await poll(hass, entry)
    await submit(hass, user_input(speedcam, token=f"{TOKEN}\nx"))
    assert TOKEN not in caplog.text

    diagnostics = json.dumps(
        await async_get_config_entry_diagnostics(hass, entry), default=str
    )
    assert '"count": 3' in diagnostics
    for secret in (TOKEN, "127.0.0.1", INSTANCE):
        assert secret not in diagnostics


def test_translations_are_complete() -> None:
    """Both languages have the same keys."""

    def keys(value, path=""):
        if not isinstance(value, dict):
            return {path}
        return set().union(*(keys(item, f"{path}.{k}") for k, item in value.items()))

    folder = Path(ROOT) / "custom_components" / DOMAIN / "translations"
    english, german = (
        keys(json.loads((folder / name).read_text("utf-8")))
        for name in ("en.json", "de.json")
    )
    assert english == german
