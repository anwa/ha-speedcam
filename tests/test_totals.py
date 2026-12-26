"""Counters that never start again, and the actions."""

from datetime import timedelta
from itertools import pairwise

import pytest

from custom_components.speedcam.const import SPEED_CLASSES
from custom_components.speedcam.statistics import statistics_store
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import add_entry, entity_id, get_state, poll


async def count_now(hass, entry) -> None:
    """Read the speedcam and then its statistics, without waiting for a timer."""
    await poll(hass, entry)
    await entry.runtime_data.statistics.async_refresh()
    await hass.async_block_till_done()


def total(hass, key: str) -> str:
    """Return a counter."""
    return get_state(hass, "sensor", f"{key}_total").state


async def test_every_value(hass, speedcam) -> None:
    """Old cars are included, each class has its lower limit but not the upper."""
    speedcam.reset()
    for speed, direction in (
        (29.9, "to_left"),
        (30.0, "to_left"),
        (50.0, "to_right"),
        (50.1, "to_right"),
        (69.9, "to_right"),
        (70.0, "to_right"),
        (40.3, None),
    ):
        speedcam.add(speed, direction, age=timedelta(days=9))
    speedcam.calibrations = [1, 2]
    speedcam.add(120.4)
    await add_entry(hass, speedcam)
    expected = {
        "count": "8",
        "over_limit": "4",
        "to_left": "2",
        "to_right": "5",
        "speed_below_30": "1",
        "speed_30_to_40": "1",
        "speed_40_to_50": "1",
        "speed_50_to_60": "2",
        "speed_60_to_70": "1",
        "speed_from_70": "2",
        "speed_sum": "460.6",
        "speed_sum_to_left": "59.9",
        "speed_sum_to_right": "360.4",
        "measured": "1.5",
    }
    assert {key: total(hass, key) for key in expected} == expected
    for key in expected:
        attributes = get_state(hass, "sensor", f"{key}_total").attributes
        assert attributes["state_class"] == "total_increasing"
    for key, value in (("month", "48.5"), ("year", "47.5")):
        state = get_state(hass, "sensor", f"v85_{key}")
        assert state.state == value
        assert state.attributes["calibrations"] == [1, 2]
    assert get_state(hass, "sensor", "calibration").state == "2"
    starts = [(query["period"], query["from"]) for query in speedcam.queries]
    assert starts == [
        ("month", "2026-12-01T00:00:00+01:00"),
        ("year", "2026-01-01T00:00:00+01:00"),
        ("year", "2026-12-26T10:00:00+01:00"),
    ]
    assert {query["to"] for query in speedcam.queries} == {"2027-01-01T00:00:00+01:00"}


def test_classes_have_no_gap() -> None:
    """Each class goes on where the one before ends."""
    limits = list(SPEED_CLASSES.values())
    assert limits[0][0] == 0
    assert all(a[1] == b[0] for a, b in pairwise(limits))


async def test_a_new_car_is_counted_at_once(hass, speedcam) -> None:
    """The poll that finds a car starts the count, not the slow timer."""
    entry = await add_entry(hass, speedcam)
    assert total(hass, "count") == "3"
    speedcam.add(61.0)
    await poll(hass, entry)
    assert (total(hass, "count"), total(hass, "over_limit")) == ("4", "1")
    requests = len(speedcam.cars_requests)
    await poll(hass, entry)
    assert len(speedcam.cars_requests) == requests, "no new car, no request"


async def test_nothing_is_lost_or_counted_twice(hass, speedcam) -> None:
    """Cars that pass while Home Assistant is away are added later."""
    entry = await add_entry(hass, speedcam)
    await hass.config_entries.async_unload(entry.entry_id)
    speedcam.add(33.0, age=timedelta(hours=2))
    speedcam.add(34.0, age=timedelta(hours=1))
    speedcam.cars_requests.clear()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert total(hass, "count") == "5"
    assert min(speedcam.cars_requests) == 3, "went on after the last counted car"

    # After a crash the file is older. The missing cars are read again.
    stored = await statistics_store(hass, entry.entry_id).async_load()
    speedcam.add(35.0)
    await count_now(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await statistics_store(hass, entry.entry_id).async_save(stored)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (total(hass, "count"), total(hass, "speed_sum")) == ("6", "216.3")


async def test_many_cars(hass, speedcam) -> None:
    """The first start reads the whole history, page by page."""
    for _ in range(2100):
        speedcam.add(40.0, "to_left", image=False)
    await add_entry(hass, speedcam)
    assert total(hass, "count") == "2103"
    assert speedcam.cars_requests == [2103, 0, 1000, 2000, 2103]


async def test_reset(hass, speedcam) -> None:
    """When the IDs start again, the counters go on."""
    entry = await add_entry(hass, speedcam)
    speedcam.reset()
    speedcam.add(20.0)
    await count_now(hass, entry)
    assert total(hass, "count") == "3"
    speedcam.add(20.0)
    await count_now(hass, entry)
    assert total(hass, "count") == "4"


async def test_failures(hass, speedcam) -> None:
    """The counters ride out two failures, and the events do not depend on them."""
    entry = await add_entry(hass, speedcam)
    statistics = entry.runtime_data.statistics
    speedcam.statistics_status = 503
    speedcam.add(44.0, "to_left")
    await poll(hass, entry)
    event = get_state(hass, "event", "car_detected")
    assert event.attributes["speed_kmh"] == 44.0
    await statistics.async_refresh()
    assert total(hass, "count") == "3"
    await statistics.async_refresh()
    assert total(hass, "count") == "unavailable"
    assert get_state(hass, "sensor", "count_today").state == "4"
    speedcam.statistics_status = 200
    await statistics.async_refresh()
    assert total(hass, "count") == "4"


async def test_older_speedcam(hass, speedcam) -> None:
    """Without the new paths all else works. They are found after an update."""
    speedcam.version, speedcam.has_statistics = "0.6.0", False
    entry = await add_entry(hass, speedcam)
    assert get_state(hass, "sensor", "count_today").state == "3"
    assert entity_id(hass, "sensor", "count_total") is None
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "get_cars")
    assert err.value.translation_key == "not_supported"
    speedcam.version, speedcam.has_statistics = "0.8.0", True
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert total(hass, "count") == "3"


async def test_unknown_values(hass, speedcam) -> None:
    """What the speedcam does not know is unknown, not 0."""
    speedcam.limit = speedcam.measured_from = None
    speedcam.v85, speedcam.calibrations = {}, []
    speedcam.reset()
    await add_entry(hass, speedcam)
    assert total(hass, "count") == "0"
    for key in ("over_limit_total", "measured_total", "v85_month", "calibration"):
        assert get_state(hass, "sensor", key).state == "unknown"


async def test_removing_deletes_the_counters(hass, speedcam) -> None:
    """No file is left behind."""
    entry = await add_entry(hass, speedcam)
    await hass.config_entries.async_unload(entry.entry_id)
    assert await statistics_store(hass, entry.entry_id).async_load()
    await hass.config_entries.async_remove(entry.entry_id)
    assert await statistics_store(hass, entry.entry_id).async_load() is None


async def call(hass, action: str, **data) -> dict:
    """Run an action."""
    return await hass.services.async_call(
        "speedcam", action, data, blocking=True, return_response=True
    )


async def test_actions(hass, speedcam) -> None:
    """The answers of the speedcam are passed on as they are."""
    entry = await add_entry(hass, speedcam)
    result = await call(hass, "get_cars", after=1, limit=1)
    assert [car["id"] for car in result["cars"]] == [2]
    times = {"start": "2026-07-01 00:00:00", "end": "2026-12-01T00:00:00+00:00"}
    speedcam.queries.clear()
    result = await call(
        hass, "get_statistics", period="hour", config_entry_id=entry.entry_id, **times
    )
    assert result["entries"][0]["measured_seconds"] == 5400
    await call(hass, "get_profile", **times)
    span = {"from": "2026-07-01T00:00:00+02:00", "to": "2026-12-01T01:00:00+01:00"}
    assert speedcam.queries == [{"period": "hour", **span}, span]

    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "get_profile", start=times["end"], end=times["start"])
    assert err.value.translation_placeholders == {"error": "to must be later"}
    speedcam.statistics_status = 500
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "get_cars")
    assert err.value.translation_key == "cannot_connect"
    assert speedcam.methods == {"GET"}
