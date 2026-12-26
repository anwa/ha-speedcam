"""A real Home Assistant core against a fake speedcam.

The helper package pytest-homeassistant-custom-component lags behind the Home
Assistant release this integration needs, so the core is set up here.
"""

import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
import sys
from types import SimpleNamespace

from aiohttp import ThreadedResolver, web
import pytest

from homeassistant import bootstrap, config_entries, loader
from homeassistant.config_entries import SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

TOKEN = "made-up-token-for-the-tests"
INSTANCE = "00000000000000000000000000000001"
PAGE = 100


class FakeSpeedcam:
    """The HTTP interface of a speedcam, with made-up cars."""

    def __init__(self) -> None:
        """Start with a few old cars."""
        self.token = TOKEN
        self.instance_id = INSTANCE
        self.version = "0.8.0"
        self.api_version = 1
        self.camera_connected: bool | None = True
        self.limit: int | None = 50
        self.day = date(2026, 12, 26)
        self.cars: list[dict] = []
        self.last_id = 0
        self.summary: dict[str, dict] = {"today": {}, "yesterday": {}}
        self.extra: dict = {}
        self.images: dict[int, bytes] = {}
        self.status = 200
        self.raw: str | None = None
        self.hang = False
        self.fail_after: int | None = None
        self.state_requests: list[str | None] = []
        self.image_requests: list[int] = []
        # Of the paths that came with 0.8.0.
        self.has_statistics = True
        self.statistics_status = 200
        self.cars_requests: list[int] = []
        self.queries: list[dict[str, str]] = []
        self.measured_from: str | None = "2026-12-26T10:00:00+01:00"
        self.measured_seconds: int | None = 5400
        self.v85 = {"month": 48.5, "year": 47.5}
        self.calibrations = [1]
        self.methods: set[str] = set()
        self.port = 0
        for speed in (30.0, 45.5, 38.8):
            self.add(speed, age=timedelta(hours=1))

    def add(
        self,
        speed: float | None,
        direction: str | None = "to_right",
        age: timedelta = timedelta(0),
        image: bool = True,
    ) -> dict:
        """Let a car pass."""
        self.last_id += 1
        time = (datetime.now().astimezone() - age).replace(microsecond=0)
        car = {
            "id": self.last_id,
            "time": time.isoformat(),
            "direction": direction,
            "speed_kmh": speed,
            "has_image": image,
            "calibration": self.calibrations[-1],
        }
        self.cars.append(car)
        if image:
            self.images[self.last_id] = b"\xff\xd8 car %d" % self.last_id
        return car

    def reset(self) -> None:
        """Lose all cars. The next one gets ID 1 again."""
        self.cars, self.images, self.last_id = [], {}, 0

    def _day(self, name: str) -> dict:
        cars = self.cars if name == "today" else []
        day = self.day if name == "today" else self.day - timedelta(days=1)
        speeds = [car["speed_kmh"] for car in cars if car["speed_kmh"] is not None]
        return {
            "date": day.isoformat(),
            "count": len(cars),
            "average_kmh": round(sum(speeds) / len(speeds), 1) if speeds else None,
            "v85_kmh": sorted(speeds)[int(len(speeds) * 0.85)] if speeds else None,
            "over_limit": (
                sum(speed > self.limit for speed in speeds) if self.limit else None
            ),
            "by_direction": {
                key: sum(car["direction"] == key for car in cars)
                for key in ("to_left", "to_right")
            },
            "fastest": (
                max(cars, key=lambda car: car["speed_kmh"] or 0) if cars else None
            ),
            **self.summary[name],
        }

    async def handle_state(self, request: web.Request) -> web.Response:
        """Answer like GET /state."""
        after = request.query.get("after")
        self.state_requests.append(after)
        if self.raw is not None:
            return web.Response(text=self.raw)
        if self.fail_after is not None:
            if self.fail_after == 0:
                return web.Response(status=503)
            self.fail_after -= 1
        new = [car for car in self.cars if after and car["id"] > int(after)]
        return web.json_response(
            {
                "api_version": self.api_version,
                "version": self.version,
                "instance_id": self.instance_id,
                "camera_connected": self.camera_connected,
                "speed_limit_kmh": self.limit,
                "directions": {"to_left": "links", "to_right": "rechts"},
                "last_id": self.last_id,
                "today": self._day("today"),
                "yesterday": self._day("yesterday"),
                "last_car": self.cars[-1] if self.cars else None,
                "cars": new[:PAGE],
                **self.extra,
            }
        )

    async def handle_cars(self, request: web.Request) -> web.Response:
        """Answer like GET /cars."""
        after, limit = int(request.query["after"]), int(request.query["limit"])
        self.cars_requests.append(after)
        new = [car for car in self.cars if car["id"] > after]
        return web.json_response({"last_id": self.last_id, "cars": new[:limit]})

    async def handle_statistics(self, request: web.Request) -> web.Response:
        """Answer like GET /statistics and /statistics/profile, with one entry."""
        query = dict(request.query)
        self.queries.append(query)
        for name in ("from", "to"):
            assert datetime.fromisoformat(query[name]).tzinfo
        if query["to"] <= query["from"]:
            return web.json_response({"error": "to must be later"}, status=400)
        entry = {
            "v85_kmh": self.v85.get(query.get("period")),
            "measured_seconds": self.measured_seconds,
            "calibrations": self.calibrations,
        }
        return web.json_response(
            {"measured_from": self.measured_from, "entries": [entry]}
        )

    async def handle_image(self, request: web.Request) -> web.Response:
        """Answer like GET /cars/<id>/image."""
        car_id = int(request.match_info["id"])
        self.image_requests.append(car_id)
        if car_id not in self.images:
            return web.json_response({"error": "not found"}, status=404)
        return web.Response(body=self.images[car_id], content_type="image/jpeg")

    @web.middleware
    async def guard(self, request: web.Request, handler) -> web.StreamResponse:
        """Check the token first, as the speedcam does."""
        self.methods.add(request.method)
        if self.hang:
            await asyncio.sleep(1)
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return web.json_response({"error": "unauthorized"}, status=401)
        if self.status != 200:
            return web.Response(
                status=self.status, headers={"Location": "/api/v1/state"}
            )
        if request.path.startswith(("/api/v1/cars", "/api/v1/statistics")) and (
            handler != self.handle_image
        ):
            if not self.has_statistics:
                return web.json_response({"error": "not found"}, status=404)
            if self.statistics_status != 200:
                return web.Response(status=self.statistics_status)
        return await handler(request)

    async def start(self) -> None:
        """Listen, on the same port as before if there was one."""
        app = web.Application(middlewares=[self.guard])
        app.router.add_get("/api/v1/state", self.handle_state)
        app.router.add_get("/api/v1/cars/{id}/image", self.handle_image)
        app.router.add_get("/api/v1/cars", self.handle_cars)
        app.router.add_get("/api/v1/statistics", self.handle_statistics)
        app.router.add_get("/api/v1/statistics/profile", self.handle_statistics)
        self._runner = web.AppRunner(app, shutdown_timeout=0)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.port)
        await site.start()
        self.port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        """Close the port and all connections."""
        await self._runner.cleanup()


@pytest.fixture
async def speedcam():
    """A running speedcam."""
    fake = FakeSpeedcam()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture(autouse=True)
def fast_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait seconds for every lost answer."""
    monkeypatch.setattr("custom_components.speedcam.client.REQUEST_TIMEOUT", 0.5)


@pytest.fixture(autouse=True)
def plain_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """Look up names without mDNS, which would talk to the real network."""

    class Resolver(ThreadedResolver):
        async def real_close(self) -> None:
            """Close, as Home Assistant calls it."""

    monkeypatch.setattr(
        "homeassistant.helpers.aiohttp_client._async_make_resolver",
        lambda hass: Resolver(),
    )


async def start_core(config_dir: Path) -> HomeAssistant:
    """Start a Home Assistant that finds the integration."""
    hass = HomeAssistant(str(config_dir))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.config.async_set_time_zone("Europe/Berlin")
    await bootstrap.async_load_base_functionality(hass)
    integration = loader.Integration.resolve_from_root(
        hass, sys.modules["custom_components"], "speedcam"
    )
    assert integration
    hass.data[loader.DATA_CUSTOM_COMPONENTS] = {"speedcam": integration}
    # The pictures register a view. Nothing here needs a web server, and a real
    # one would open a port.
    hass.http = SimpleNamespace(register_view=lambda view: None)
    hass.config.components.add("http")
    return hass


@pytest.fixture
async def hass(tmp_path: Path):
    """A running Home Assistant."""
    hass = await start_core(tmp_path)
    yield hass
    await hass.async_stop(force=True)


def user_input(speedcam: FakeSpeedcam, **changes) -> dict:
    """Return what the user enters."""
    return {"host": "127.0.0.1", "port": speedcam.port, "token": TOKEN, **changes}


async def submit(hass: HomeAssistant, data: dict) -> dict:
    """Fill in the form for a new speedcam."""
    flow = await hass.config_entries.flow.async_init(
        "speedcam", context={"source": SOURCE_USER}
    )
    assert flow["type"] == "form", flow
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def add_entry(hass: HomeAssistant, speedcam: FakeSpeedcam) -> ConfigEntry:
    """Set up the speedcam."""
    result = await submit(hass, user_input(speedcam))
    assert result["type"] == "create_entry", result
    return result["result"]


async def poll(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Read the speedcam now."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, domain: str, key: str) -> str | None:
    """Return the entity ID of a value."""
    return er.async_get(hass).async_get_entity_id(
        domain, "speedcam", f"{INSTANCE}_{key}"
    )


def get_state(hass: HomeAssistant, domain: str, key: str) -> State | None:
    """Return the state of a value."""
    found = entity_id(hass, domain, key)
    return hass.states.get(found) if found else None
