"""Sensors and pictures."""

from datetime import timedelta

import pytest

from homeassistant.components.image import async_get_image
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .conftest import INSTANCE, add_entry, entity_id, get_state, poll

KMH = ("km/h", "speed", "measurement")
TOTAL = (None, None, "total")
EXPECTED = {
    "last_speed": ("38.8", *KMH),
    "last_direction": ("to_right", None, "enum", None),
    "count_today": ("3", *TOTAL),
    "over_limit_today": ("0", *TOTAL),
    "average_today": ("38.1", *KMH),
    "v85_today": ("45.5", *KMH),
    "maximum_today": ("45.5", *KMH),
}


async def test_sensors(hass, speedcam) -> None:
    """Values, units and classes arrive, the rest is switched off."""
    speedcam.extra = {"something_new": {"a": 1}}
    entry = await add_entry(hass, speedcam)
    seen = {}
    for key in EXPECTED:
        state = get_state(hass, "sensor", key)
        seen[key] = (
            state.state,
            state.attributes.get("unit_of_measurement"),
            state.attributes.get("device_class"),
            state.attributes.get("state_class"),
        )
    assert seen == EXPECTED
    assert get_state(hass, "sensor", "last_time").attributes["device_class"] == (
        "timestamp"
    )
    assert get_state(hass, "sensor", "count_today").attributes["last_reset"] == (
        "2026-12-26T00:00:00+01:00"
    )
    camera = get_state(hass, "binary_sensor", "camera_connected")
    assert (camera.state, camera.attributes["device_class"]) == ("on", "connectivity")

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    disabled = {
        entity.unique_id.removeprefix(f"{INSTANCE}_")
        for entity in entities
        if entity.disabled_by
    }
    day = ("count", "over_limit", "to_left", "to_right", "average", "v85", "maximum")
    assert disabled == {"to_left_today", "to_right_today"} | {
        f"{key}_yesterday" for key in day
    }
    assert get_state(hass, "sensor", "count_today").name == "Speedcam Cars today"
    assert len(speedcam.state_requests) == 2, "one for the form, one for the start"


async def test_disabled_sensors_work(hass, speedcam) -> None:
    """What is switched on later has the right values."""
    speedcam.add(20.0, "to_left")
    speedcam.summary["yesterday"] = {
        "count": 321,
        "average_kmh": 41.3,
        "v85_kmh": 48.0,
        "over_limit": 7,
        "by_direction": {"to_left": 121, "to_right": 200},
        "fastest": {**speedcam.cars[0], "speed_kmh": 83.1},
    }
    entry = await add_entry(hass, speedcam)
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        registry.async_update_entity(entity.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    expected = {
        "to_left_today": "1",
        "to_right_today": "3",
        "count_yesterday": "321",
        "over_limit_yesterday": "7",
        "to_left_yesterday": "121",
        "to_right_yesterday": "200",
        "average_yesterday": "41.3",
        "v85_yesterday": "48.0",
        "maximum_yesterday": "83.1",
    }
    assert {key: get_state(hass, "sensor", key).state for key in expected} == expected
    attributes = get_state(hass, "sensor", "count_yesterday").attributes
    assert attributes["state_class"] == "measurement"
    assert "last_reset" not in attributes


async def test_missing_values(hass, speedcam) -> None:
    """Without limit, cars and camera the entities are unknown, not gone."""
    speedcam.reset()
    speedcam.limit = None
    speedcam.camera_connected = None
    await add_entry(hass, speedcam)
    assert get_state(hass, "sensor", "count_today").state == "0"
    for key in ("over_limit_today", "average_today", "maximum_today", "last_time"):
        assert get_state(hass, "sensor", key).state == "unknown"
    assert get_state(hass, "binary_sensor", "camera_connected").state == "unknown"
    assert get_state(hass, "image", "last_car").state == "unknown"


async def test_camera_and_version(hass, speedcam) -> None:
    """A lost camera and an updated speedcam show without a restart."""
    entry = await add_entry(hass, speedcam)
    speedcam.camera_connected = False
    speedcam.version = "0.7.0"
    await poll(hass, entry)
    assert get_state(hass, "binary_sensor", "camera_connected").state == "off"
    assert get_state(hass, "sensor", "count_today").state == "3"
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.sw_version == "0.7.0"


async def _picture(hass, key: str) -> bytes:
    return (await async_get_image(hass, entity_id(hass, "image", key))).content


async def test_pictures_are_loaded_once_per_car(hass, speedcam) -> None:
    """The picture belongs to the car, and polling does not load it."""
    entry = await add_entry(hass, speedcam)
    assert speedcam.image_requests == []
    for _ in range(2):
        assert await _picture(hass, "last_car") == b"\xff\xd8 car 3"
        assert await _picture(hass, "fastest_today") == b"\xff\xd8 car 2"
        await poll(hass, entry)
    assert speedcam.image_requests == [3, 2]
    fastest = get_state(hass, "image", "fastest_today")

    speedcam.add(35.0)
    await poll(hass, entry)
    assert await _picture(hass, "last_car") == b"\xff\xd8 car 4"
    assert await _picture(hass, "fastest_today") == b"\xff\xd8 car 2"
    assert speedcam.image_requests == [3, 2, 4]
    assert get_state(hass, "image", "fastest_today").state == fastest.state


async def test_two_cars_in_the_same_second(hass, speedcam) -> None:
    """The address of the picture changes, so that the dashboard loads it."""
    entry = await add_entry(hass, speedcam)
    first = speedcam.add(35.0)
    await poll(hass, entry)
    assert await _picture(hass, "last_car") == b"\xff\xd8 car 4"
    before = get_state(hass, "image", "last_car")
    speedcam.add(36.0)["time"] = first["time"]
    await poll(hass, entry)
    after = get_state(hass, "image", "last_car")
    assert after.state == before.state
    assert after.attributes["entity_picture"] != before.attributes["entity_picture"]
    assert await _picture(hass, "last_car") == b"\xff\xd8 car 5"


async def test_missing_pictures(hass, speedcam) -> None:
    """No picture is better than the picture of another car."""
    entry = await add_entry(hass, speedcam)
    assert await _picture(hass, "last_car")
    car = speedcam.add(35.0, image=False)
    await poll(hass, entry)
    assert get_state(hass, "image", "last_car").state == "unknown"
    with pytest.raises(HomeAssistantError):
        await _picture(hass, "last_car")
    assert speedcam.image_requests == [3]

    # The picture may follow later.
    speedcam.images[car["id"]] = b"\xff\xd8 late"
    speedcam.cars[-1] = {**car, "has_image": True}
    await poll(hass, entry)
    assert await _picture(hass, "last_car") == b"\xff\xd8 late"

    # It may be announced, but already deleted.
    speedcam.add(36.0)
    del speedcam.images[speedcam.last_id]
    await poll(hass, entry)
    for _ in range(2):
        with pytest.raises(HomeAssistantError):
            await _picture(hass, "last_car")
        await poll(hass, entry)
    assert get_state(hass, "image", "last_car").state == "unknown"
    assert speedcam.image_requests == [3, 4, 5]

    # A failure is not final.
    speedcam.add(37.0)
    await poll(hass, entry)
    speedcam.status = 500
    with pytest.raises(HomeAssistantError):
        await _picture(hass, "last_car")
    speedcam.status = 200
    assert await _picture(hass, "last_car") == b"\xff\xd8 car 6"


async def test_midnight(hass, speedcam) -> None:
    """The day starts again: counts from zero, everything else unknown."""
    entry = await add_entry(hass, speedcam)
    assert await _picture(hass, "fastest_today")
    speedcam.day += timedelta(days=1)
    speedcam.summary["today"] = {
        "count": 0,
        "average_kmh": None,
        "v85_kmh": None,
        "fastest": None,
    }
    await poll(hass, entry)
    count = get_state(hass, "sensor", "count_today")
    assert (count.state, count.attributes["last_reset"]) == (
        "0",
        "2026-12-27T00:00:00+01:00",
    )
    for key in ("average_today", "v85_today", "maximum_today"):
        assert get_state(hass, "sensor", key).state == "unknown"
    assert get_state(hass, "image", "fastest_today").state == "unknown"
    assert get_state(hass, "sensor", "last_speed").state == "38.8"
    assert get_state(hass, "image", "last_car").state != "unknown"
