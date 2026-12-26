"""Exactly one event per car, and none for old cars."""

from datetime import timedelta

import pytest

from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.trigger import (
    async_initialize_triggers,
    async_validate_trigger_config,
)
from homeassistant.setup import async_setup_component

from .conftest import add_entry, entity_id, get_state, poll


@pytest.fixture
def seen(hass):
    """Collect the cars that an automation would see."""
    cars: list[tuple[int, float | None, str]] = []

    @callback
    def changed(event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if (
            new
            and new.domain == "event"
            and old
            and old.state not in ("unavailable", new.state)
            and new.state != "unavailable"
        ):
            car = new.attributes
            cars.append((car["car_id"], car["speed_kmh"], car["event_type"]))

    hass.bus.async_listen("state_changed", changed)
    return cars


async def test_no_old_cars_at_the_start(hass, speedcam, seen) -> None:
    """Cars from before the start are never reported, not even recent ones."""
    speedcam.add(88.0)
    entry = await add_entry(hass, speedcam)
    await poll(hass, entry)
    assert seen == []
    assert get_state(hass, "event", "car_detected").state == "unknown"
    assert speedcam.state_requests[-1] == "4"


async def test_several_cars_in_one_poll(hass, speedcam, seen) -> None:
    """Each car gets its own event with its own values."""
    entry = await add_entry(hass, speedcam)
    speedcam.add(41.0, "to_left")
    speedcam.add(72.5, "to_right")
    car = speedcam.add(41.0, "to_left")
    await poll(hass, entry)
    assert seen == [(4, 41.0, "to_left"), (5, 72.5, "to_right"), (6, 41.0, "to_left")]
    state = get_state(hass, "event", "car_detected")
    assert state.attributes["time"] == car["time"]
    await poll(hass, entry)
    assert len(seen) == 3


async def test_an_automation_sees_every_car(hass, speedcam) -> None:
    """The trigger "Event received" fires per car, also right after an outage."""
    assert await async_setup_component(hass, "event", {})
    entry = await add_entry(hass, speedcam)
    fast = []

    @callback
    def action(variables, context=None) -> None:
        speed = variables["trigger"]["to_state"].attributes["speed_kmh"]
        if speed > 70:
            fast.append(speed)

    config = await async_validate_trigger_config(
        hass,
        cv.TRIGGER_SCHEMA(
            {
                "trigger": "event.received",
                "target": {"entity_id": entity_id(hass, "event", "car_detected")},
                "options": {"event_type": ["to_left", "to_right"]},
            }
        ),
    )
    remove = await async_initialize_triggers(
        hass, config, action, "test", "test", lambda *args, **kwargs: None
    )
    for speed in (71.0, 40.0, 80.0):
        speedcam.add(speed)
    await poll(hass, entry)
    assert fast == [71.0, 80.0]

    speedcam.status = 503
    for _ in range(3):
        await poll(hass, entry)
    assert get_state(hass, "event", "car_detected").state == "unavailable"
    speedcam.status = 200
    speedcam.add(90.0)
    await poll(hass, entry)
    assert fast == [71.0, 80.0, 90.0]
    remove()


async def test_outage(hass, speedcam, seen) -> None:
    """Two failed polls go unnoticed. Afterwards only recent cars are reported."""
    entry = await add_entry(hass, speedcam)
    states = []
    await speedcam.stop()
    for _ in range(3):
        await poll(hass, entry)
        states.append(get_state(hass, "sensor", "last_speed").state)
    assert states == ["38.8", "38.8", "unavailable"]
    assert get_state(hass, "event", "car_detected").state == "unavailable"

    speedcam.add(91.0, age=timedelta(minutes=5, seconds=10))
    speedcam.add(52.0, age=timedelta(minutes=4, seconds=50))
    await speedcam.start()
    await poll(hass, entry)
    assert seen == [(5, 52.0, "to_right")]
    assert get_state(hass, "sensor", "last_speed").state == "52.0"
    await poll(hass, entry)
    assert len(seen) == 1


async def test_a_failed_poll_does_not_repeat_events(hass, speedcam, seen) -> None:
    """The last values are kept, but the last cars are not reported again."""
    entry = await add_entry(hass, speedcam)
    speedcam.add(44.0)
    await poll(hass, entry)
    speedcam.status = 500
    await poll(hass, entry)
    speedcam.status = 200
    await poll(hass, entry)
    assert [car[0] for car in seen] == [4]


async def test_more_cars_than_fit_in_one_answer(hass, speedcam, seen) -> None:
    """All pages are read, and nothing is lost or doubled if one fails."""
    entry = await add_entry(hass, speedcam)
    for _ in range(230):
        speedcam.add(50.0)
    speedcam.fail_after = 1
    await poll(hass, entry)
    assert seen == []
    speedcam.fail_after = None
    await poll(hass, entry)
    assert [car[0] for car in seen] == list(range(4, 234))


async def test_restart(hass, speedcam, seen) -> None:
    """Cars that passed while Home Assistant was away are not reported."""
    entry = await add_entry(hass, speedcam)
    speedcam.add(47.0)
    await poll(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    speedcam.add(95.0)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await poll(hass, entry)
    assert [car[0] for car in seen] == [4]
    speedcam.add(48.0)
    await poll(hass, entry)
    assert [car[0] for car in seen] == [4, 6]


async def test_reset_of_the_speedcam(hass, speedcam, seen) -> None:
    """After a reset the IDs start again. Its first cars are not reported."""
    entry = await add_entry(hass, speedcam)
    speedcam.reset()
    speedcam.add(60.0)
    await poll(hass, entry)
    assert seen == []
    assert get_state(hass, "sensor", "last_speed").state == "60.0"
    speedcam.add(61.0)
    await poll(hass, entry)
    assert seen == [(2, 61.0, "to_right")]
    speedcam.reset()
    await poll(hass, entry)
    assert get_state(hass, "sensor", "last_speed").state == "unknown"
    speedcam.add(62.0)
    await poll(hass, entry)
    assert seen[1:] == [(1, 62.0, "to_right")]


async def test_missing_values_and_gaps(hass, speedcam, seen) -> None:
    """A car without direction or speed is still a car, and IDs may be missing."""
    entry = await add_entry(hass, speedcam)
    speedcam.add(None, None)
    speedcam.last_id += 1
    await poll(hass, entry)
    assert seen == [(4, None, "unknown_direction")]
    assert get_state(hass, "sensor", "last_direction").state == "unknown"
    speedcam.add(33.0, "to_left")
    await poll(hass, entry)
    assert speedcam.state_requests[-1] == "5"
    assert seen[1:] == [(6, 33.0, "to_left")]
