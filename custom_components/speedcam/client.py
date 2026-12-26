"""Talk to the HTTP interface of the speedcam. It is only ever read."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
import json
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

API_VERSION = 1
REQUEST_TIMEOUT = 5


class SpeedcamError(Exception):
    """The speedcam gave no usable answer."""


class InvalidTokenError(SpeedcamError):
    """The speedcam does not accept the token."""


class UnexpectedAnswerError(SpeedcamError):
    """Something answered, but not like a speedcam."""


class UnsupportedVersionError(SpeedcamError):
    """The speedcam speaks another version of the interface."""

    def __init__(self, version: Any) -> None:
        """Keep the version for the error message."""
        super().__init__(f"interface version {version}")
        self.version = str(version)


@dataclass(frozen=True, slots=True)
class Car:
    """One measured car."""

    id: int
    time: datetime
    direction: str | None
    speed_kmh: float | None
    has_image: bool

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Car:
        """Read a car from an answer."""
        time = datetime.fromisoformat(data["time"])
        if time.tzinfo is None:
            raise ValueError("time without time zone")
        return cls(
            int(data["id"]),
            time,
            data.get("direction"),
            data.get("speed_kmh"),
            bool(data.get("has_image")),
        )


@dataclass(frozen=True, slots=True)
class Day:
    """The numbers of one day."""

    date: date
    count: int | None
    average_kmh: float | None
    v85_kmh: float | None
    over_limit: int | None
    by_direction: Mapping[str, int | None]
    fastest: Car | None

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Day:
        """Read a day from an answer."""
        fastest = data.get("fastest")
        return cls(
            date.fromisoformat(data["date"]),
            data.get("count"),
            data.get("average_kmh"),
            data.get("v85_kmh"),
            data.get("over_limit"),
            dict(data.get("by_direction") or {}),
            Car.from_json(fastest) if fastest else None,
        )


@dataclass(frozen=True, slots=True)
class State:
    """One answer of the speedcam."""

    version: str | None
    instance_id: str
    camera_connected: bool | None
    speed_limit_kmh: float | None
    last_id: int
    today: Day
    yesterday: Day
    last_car: Car | None
    cars: tuple[Car, ...]

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> State:
        """Read an answer. Fields that are not known here are ignored."""
        if data["api_version"] != API_VERSION:
            raise UnsupportedVersionError(data["api_version"])
        if not data["instance_id"]:
            raise ValueError("no instance_id")
        last_car = data.get("last_car")
        return cls(
            data.get("version"),
            str(data["instance_id"]),
            data.get("camera_connected"),
            data.get("speed_limit_kmh"),
            int(data["last_id"]),
            Day.from_json(data["today"]),
            Day.from_json(data["yesterday"]),
            Car.from_json(last_car) if last_car else None,
            tuple(Car.from_json(car) for car in data.get("cars") or ()),
        )


class SpeedcamClient:
    """One speedcam."""

    def __init__(
        self, session: ClientSession, host: str, port: int, token: str
    ) -> None:
        """Remember where the speedcam is."""
        self._session = session
        self._host = host
        self._port = port
        self._token = token

    async def async_state(self, after: int | None = None) -> State:
        """Return the current state and up to 100 cars that follow an ID."""
        query = {} if after is None else {"after": str(after)}
        status, _, body = await self._async_get("state", query)
        if status != 200:
            raise UnexpectedAnswerError(f"HTTP status {status}")
        try:
            return State.from_json(json.loads(body))
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            raise UnexpectedAnswerError(f"{type(err).__name__}: {err}") from err

    async def async_image(self, car_id: int) -> bytes | None:
        """Return the picture of a car, or None if there is none (any more)."""
        status, content_type, body = await self._async_get(f"cars/{car_id}/image")
        if status == 404:
            return None
        if status != 200 or content_type != "image/jpeg" or not body:
            raise UnexpectedAnswerError(f"HTTP status {status}, {content_type}")
        return body

    async def _async_get(
        self, path: str, query: Mapping[str, str] | None = None
    ) -> tuple[int, str, bytes]:
        """Return status, content type and body of an answer."""
        try:
            url = URL.build(
                scheme="http",
                host=self._host,
                port=self._port,
                path=f"/api/v1/{path}",
                query=query,
            )
            async with self._session.get(
                url,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=ClientTimeout(total=REQUEST_TIMEOUT),
                # The token is meant for this address only.
                allow_redirects=False,
            ) as response:
                if response.status == 401:
                    raise InvalidTokenError("token not accepted")
                return response.status, response.content_type, await response.read()
        except TimeoutError as err:
            raise SpeedcamError("no answer in time") from err
        except (ClientError, OSError) as err:
            raise SpeedcamError(str(err) or type(err).__name__) from err
        except ValueError:
            # Its text may quote the token, e.g. one with a line break.
            raise SpeedcamError("invalid host or token") from None
