"""Long-term statistics across midnight, with a real recorder."""

from datetime import timedelta

import pytest

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    statistics_during_period,
)
from homeassistant.components.recorder.tasks import StatisticsTask
from homeassistant.core import CoreState
from homeassistant.helpers.recorder import async_initialize_recorder
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import add_entry, entity_id, poll


@pytest.fixture
async def recorder(hass, tmp_path):
    """A recorder that writes at once."""
    hass.set_state(CoreState.running)
    async_initialize_recorder(hass)
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    assert await async_setup_component(
        hass, "recorder", {"recorder": {"db_url": url, "commit_interval": 0}}
    )
    instance = get_instance(hass)
    await instance.async_db_ready
    return instance


async def test_the_sum_survives_midnight(hass, recorder, speedcam) -> None:
    """Every car counts once, even if the new day already has more cars.

    3 cars, then 5, then midnight during an outage, then 9 cars on the new day.
    A sensor that only notices drops would lose the 5 cars of the first day.
    """
    assert await async_setup_component(hass, "sensor", {})
    entry = await add_entry(hass, speedcam)
    count = entity_id(hass, "sensor", "count_today")
    start = dt_util.utcnow().replace(second=0, microsecond=0)
    start -= timedelta(minutes=start.minute % 5)

    speedcam.summary["today"] = {"count": 5}
    await poll(hass, entry)
    speedcam.day += timedelta(days=1)
    speedcam.summary["today"] = {"count": 9}
    await poll(hass, entry)
    await hass.async_block_till_done()
    await recorder.async_add_executor_job(recorder.block_till_done)

    recorder.queue_task(StatisticsTask(start, False))
    await recorder.async_add_executor_job(recorder.block_till_done)
    result = await recorder.async_add_executor_job(
        statistics_during_period,
        hass,
        start - timedelta(minutes=5),
        None,
        {count},
        "5minute",
        None,
        {"state", "sum"},
    )
    [row] = result[count]
    # The sum starts at the first value, which was 3.
    assert (row["state"], row["sum"]) == (9.0, 5 - 3 + 9)
