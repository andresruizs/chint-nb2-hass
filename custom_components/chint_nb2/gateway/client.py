"""Client for one SMG open protocol gateway."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from itertools import batched
import json
import logging
import random
import re
import time
from typing import Any, Final

from .const import (
    MAX_DEVICES_PER_REQUEST,
    MAX_POINTS_PER_REQUEST,
    TOPIC_PREFIX,
    Command,
    GatewayPoint,
    Point,
)
from .exceptions import (
    BreakerOfflineError,
    CommandCancelledError,
    CommandRejectedError,
    GatewayTimeoutError,
)
from .models import Breaker, DeviceUpdate, PointScale, PointValue

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT: Final = 10.0

_TOPIC_PATTERN = re.compile(rf"{TOPIC_PREFIX}/(?P<serial>[0-9A-Za-z]+)/point/report")


def serial_from_topic(topic: str) -> str | None:
    """Return the serial number of the gateway that published a report."""
    match = _TOPIC_PATTERN.fullmatch(topic)
    return match["serial"] if match else None


class GatewayClient:
    """Talk to a gateway through functions that publish and receive MQTT messages.

    The owner has to subscribe to `topics` and pass each message to
    `handle_message`.
    """

    def __init__(
        self,
        serial: str,
        publish: Callable[[str, str], Awaitable[None]],
        on_report: Callable[[list[DeviceUpdate]], None] | None = None,
        *,
        request_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client."""
        self.serial = serial
        self._publish = publish
        self._on_report = on_report
        self._timeout = request_timeout
        self._base = f"{TOPIC_PREFIX}/{serial}"
        self.scale = PointScale()
        # The RS-485 bus handles one request at a time.
        self._lock = asyncio.Lock()
        self._pending: tuple[str, str, asyncio.Future[dict[str, Any]]] | None = None

    @property
    def topics(self) -> tuple[str, ...]:
        """Return the topics the client needs to receive."""
        return tuple(
            f"{self._base}/{action}"
            for action in (
                "list/getack",
                "point/getack",
                "point/setack",
                "point/report",
            )
        )

    def handle_message(self, topic: str, payload: str | bytes | bytearray) -> None:
        """Process a message of the gateway."""
        try:
            data = json.loads(payload)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            _LOGGER.debug("Ignoring invalid message on %s: %s", topic, payload)
            return

        if topic == f"{self._base}/point/report":
            if self._on_report and (updates := _parse_updates(data)):
                self._on_report(updates)
            return

        # Other clients of the broker may be using the gateway too, so answers to
        # requests that are not ours are expected.
        if self._pending is None:
            return
        expected_topic, msgid, future = self._pending
        if (
            topic == expected_topic
            and str(data.get("msgid")) == msgid
            and not future.done()
        ):
            future.set_result(data)

    async def get_breakers(self) -> list[Breaker]:
        """Return the breakers registered in the gateway."""
        breakers: dict[str, Breaker] = {}
        offset = 0
        while True:
            answer = await self._request(
                "list/get",
                {"list": {"cnt": MAX_DEVICES_PER_REQUEST, "offset": offset}},
            )
            page = answer.get("list")
            if not isinstance(page, dict):
                break
            devices = page.get("devs")
            if not isinstance(devices, list) or not devices:
                break
            for device in devices:
                if breaker := Breaker.from_payload(device):
                    breaker.scale = self.scale
                    breakers[breaker.serial] = breaker
            offset += len(devices)
            total = page.get("mxcnt")
            if not isinstance(total, int) or offset >= total:
                break
        return list(breakers.values())

    async def get_points(self, serial: str, points: Iterable[str]) -> DeviceUpdate:
        """Read points of a breaker, or of the gateway if its serial is given."""
        values: dict[str, PointValue] = {}
        online: bool | None = None
        for batch in batched(points, MAX_POINTS_PER_REQUEST, strict=False):
            answer = await self._request(
                "point/get",
                {
                    "point": {
                        "devs": [{"did": serial, "points": [{"k": k} for k in batch]}]
                    }
                },
            )
            if (update := _find_update(answer, serial)) is None:
                online = False
                break
            values.update(update.values)
            if update.online is not None:
                online = update.online
            if online is False:
                break
        return DeviceUpdate(serial, online, values)

    async def send_command(
        self,
        serial: str,
        command: Command,
        *,
        is_wanted: Callable[[], bool] | None = None,
    ) -> None:
        """Send a command to a breaker.

        If given, `is_wanted` is checked right before sending it, as it may have
        waited for other requests.
        """
        await self._set(serial, Point.CONTROL, command, is_wanted)

    async def set_point(self, serial: str, point: Point, value: int) -> None:
        """Write a point and check that the gateway accepted it."""
        await self._set(serial, point, value)

    async def set_report_cycle(self, minutes: int) -> None:
        """Set how often the gateway publishes the measurements by itself."""
        await self._set(self.serial, GatewayPoint.REPORT_CYCLE, minutes)

    async def restart(self) -> None:
        """Restart the gateway, which may not have time to answer."""
        topic, payload, _ = self._build(
            "point/set", _set_body(self.serial, GatewayPoint.RESTART, 1)
        )
        async with self._lock:
            await self._publish(topic, payload)

    async def _set(
        self,
        serial: str,
        key: str,
        value: int,
        is_wanted: Callable[[], bool] | None = None,
    ) -> None:
        """Write a value and check the answer."""
        answer = await self._request(
            "point/set", _set_body(serial, key, value), is_wanted
        )
        update = _find_update(answer, serial)
        if update is not None and update.online is False:
            raise BreakerOfflineError(f"{serial} is offline")
        if update is None or update.values.get(key) is None:
            raise CommandRejectedError(f"{serial} rejected {key}={value}")

    def _build(self, action: str, body: dict[str, Any]) -> tuple[str, str, str]:
        """Return the topic, payload and message id of a request."""
        msgid = str(random.randint(1_000_000, 999_999_999))
        payload = json.dumps(
            {"msgid": msgid, "time": int(time.time() * 1000), **body},
            separators=(",", ":"),
        )
        return f"{self._base}/{action}", payload, msgid

    async def _request(
        self,
        action: str,
        body: dict[str, Any],
        is_wanted: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Publish a request and wait for its answer."""
        topic, payload, msgid = self._build(action, body)
        async with self._lock:
            if is_wanted and not is_wanted():
                raise CommandCancelledError(f"{action} is no longer wanted")
            future: asyncio.Future[dict[str, Any]] = (
                asyncio.get_running_loop().create_future()
            )
            self._pending = (f"{topic}ack", msgid, future)
            try:
                await self._publish(topic, payload)
                async with asyncio.timeout(self._timeout):
                    return await future
            except TimeoutError as err:
                raise GatewayTimeoutError(
                    f"Gateway {self.serial} did not answer to {action}"
                ) from err
            finally:
                self._pending = None


def _set_body(serial: str, key: str, value: int) -> dict[str, Any]:
    """Return the body of a write request."""
    return {
        "point": {"devs": [{"did": serial, "points": [{"k": key, "v": int(value)}]}]}
    }


def _parse_updates(data: dict[str, Any]) -> list[DeviceUpdate]:
    """Return the updates in a message.

    The protocol document puts them under "point", but the screenshots of the
    configuration guide show reports that use "report".
    """
    for root in ("point", "report"):
        content = data.get(root)
        if isinstance(content, dict) and isinstance(
            devices := content.get("devs"), list
        ):
            return [
                update
                for item in devices
                if (update := DeviceUpdate.from_payload(item))
            ]
    return []


def _find_update(data: dict[str, Any], serial: str) -> DeviceUpdate | None:
    """Return the update of one device."""
    return next(
        (update for update in _parse_updates(data) if update.serial == serial), None
    )
