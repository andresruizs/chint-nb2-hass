"""Simulated gateway that follows the MQTT communication table V1.9.

It also does what real gateways with firmware V1.5.3 were seen doing: they always
report `RemoteLock` as 0, so the lock has to be read through RS-485.
"""

from collections.abc import Callable
import json
from typing import Any

GATEWAY = "0107011547A400000001"
SINGLE_PHASE = "01040372221204000009"  # NB2LE-40ZT C16
THREE_PHASE = "01040348231028000109"  # NB2 (four poles), C63

SINGLE_PHASE_VALUES: dict[str, Any] = {
    "error": 0,
    "swStat": 1,
    "VErrorLock": 0,
    "RemoteLock": 0,
    "model": 0,
    "Ia": 4.996,
    "Ib": 0,
    "Ic": 0,
    "Ua": 219.97,
    "Ub": 0,
    "Uc": 0,
    "PFt": 0.99,
    "Fre": 50.04,
    "Id": 0,
    "Pa": 1099.2,
    "Pt": 1099.2,
    "elec": 3185,
    "TempChip": 27,
    "EventR": 7,
    "EventT": "2000-01-01 03:01:21",
    "Life": 438,
    "LeakLife": 0,
}
THREE_PHASE_VALUES: dict[str, Any] = {
    **SINGLE_PHASE_VALUES,
    "Ua": 227.01,
    "Ub": 228.86,
    "Uc": 227.9,
    "Pb": 10,
    "Pc": 20,
    "PFa": 0.9,
    "PFb": 0.9,
    "PFc": 0.9,
    "Relec": 100,
    "Qt": 5,
    "St": 1100,
    "ChangeR": 101,
    "ChangeT": "2026-12-01 10:00:00",
    "LeakLife": 0,
}


RAW_FACTORS = {
    **dict.fromkeys(("Ia", "Ib", "Ic"), 1000),
    **dict.fromkeys(("Ua", "Ub", "Uc", "Fre", "PFt", "PFa", "PFb", "PFc"), 100),
    **dict.fromkeys(("Pa", "Pb", "Pc", "Pt", "Qt", "St"), 10),
}


def to_raw(values: dict[str, Any]) -> dict[str, Any]:
    """Return the values as they are in the registers of the breaker."""
    return {
        k: round(v * RAW_FACTORS[k]) if k in RAW_FACTORS else v
        for k, v in values.items()
    }


class FakeGateway:
    """Answer the requests published to the gateway."""

    def __init__(self, send: Callable[[str, str], None]) -> None:
        """Initialize the gateway."""
        self._send = send
        self.breakers = {
            SINGLE_PHASE: dict(SINGLE_PHASE_VALUES),
            THREE_PHASE: dict(THREE_PHASE_VALUES),
        }
        self.registered = [SINGLE_PHASE, THREE_PHASE]
        self.offline: set[str] = set()
        self.values: dict[str, Any] = {
            "sver": "V1.3.0",
            "hver": "V1.0.0",
            "mac": "84:FC:E6:00:00:01",
            "general_cycle": 1,
            "time_zone": "UTC+1",
            "cur_ip_addr": "192.168.1.60",
        }
        self.silent = False
        self.silent_for: set[str] = set()
        self.rs485 = True
        self.rules: dict[str, list[dict[str, Any]]] = {}
        self.rule_requests: list[tuple[str, str]] = []
        self.keeps_rules = True
        self.searches = 0
        self.reject = False
        self.stuck = False
        self.written: list[tuple[str, str, Any]] = []
        self.read: list[tuple[str, list[str]]] = []

    def handle(self, topic: str, payload: str) -> None:
        """Process a request."""
        action = topic.removeprefix(f"dev/gw/{GATEWAY}/")
        if self.silent or action == topic:
            return
        data = json.loads(payload)
        if action == "list/get":
            self._answer(action, data, {"list": self._list(data["list"])})
        elif action in ("point/get", "point/set"):
            device = data["point"]["devs"][0]
            if device["did"] in self.silent_for:
                return
            operate = self._get if action == "point/get" else self._set
            self._answer(action, data, {"point": {"devs": [operate(device)]}})

        elif action in ("rule/add", "rule/del"):
            (rule,) = data["rule"]["rules"]
            self.rule_requests.append((action, rule["did"]))
            if self.keeps_rules:
                status = self._rule(action, rule)
                # Real firmware omits did in the answer to a single addition.
                answer = {"status": status}
                if action == "rule/del":
                    answer = {"did": rule["did"], "status": status}
                self._answer(action, data, {"rule": {"rules": [answer]}})
        elif action == "list/add":
            assert data["list"] == {"act": "auto"}
            self.searches += 1
        elif action == "rs485/set" and self.rs485:
            self._answer(action, data, {"485_recv": self._modbus(data["485_send"])})

    def _rule(self, action: str, rule: dict[str, Any]) -> str:
        """Keep one list of schedules for each breaker, like the real ones."""
        if action == "rule/del":
            self.rules.pop(rule["did"], None)
            return "deleted"
        if rule["did"] in self.rules:
            return "rule did duplicate"
        assert 0 < len(rule["act"]) <= 10
        assert all(len(act["cron"]) <= 98 for act in rule["act"])
        self.rules[rule["did"]] = rule["act"]
        return "added"

    def _modbus(self, frame: str) -> str | None:
        """Answer the reading of the status register, or None if it is offline."""
        request = bytes.fromhex(frame)
        assert request[1:] == bytes((3, 0, 0x20, 0, 1))
        serial = self.registered[request[0] - 100]
        breaker = self.breakers[serial]
        if serial in self.offline or (locked := breaker.get("RemoteLock")) is None:
            return None
        status = (0x20 if locked else 0x40) | (0x80 if breaker.get("swStat") else 0)
        return bytes((request[0], 3, 2, 0, status, 0x5C, 0x7B)).hex(" ")

    def report(self, serial: str, root: str = "report", **values: Any) -> None:
        """Publish values without being asked."""
        self.breakers.setdefault(serial, {}).update(values)
        self.send(
            "point/report",
            {
                "msgid": "4",
                "time": 1733886832856,
                root: {
                    "devs": [
                        {
                            "did": serial,
                            "online": 1,
                            "points": [
                                {"k": k, "v": 0 if k == "RemoteLock" else v}
                                for k, v in values.items()
                            ],
                        }
                    ]
                },
            },
        )

    def send(self, action: str, body: Any) -> None:
        """Publish a message."""
        payload = body if isinstance(body, str) else json.dumps(body)
        self._send(f"dev/gw/{GATEWAY}/{action}", payload)

    def _answer(self, action: str, request: dict[str, Any], body: Any) -> None:
        self.send(f"{action}ack", {"msgid": request["msgid"], "time": 1, **body})

    def _list(self, request: dict[str, int]) -> dict[str, Any]:
        offset = request["offset"]
        page = self.registered[offset : offset + request["cnt"]]
        return {
            "cnt": len(page),
            "offset": offset,
            "mxcnt": len(self.registered),
            "devs": [
                {
                    "did": serial,
                    "model": serial[:8],
                    "type": "modbus",
                    "sver": "V4.14",
                    "hver": "V0.99",
                    "modbus": {
                        "num": 0,
                        "addr": 100 + self.registered.index(serial),
                        "port": 1,
                        "baud_rate": 19200,
                        "parity": 2,
                        "data_bits": 3,
                        "stop_bits": 1,
                    },
                }
                for serial in page
            ],
        }

    def _get(self, device: dict[str, Any]) -> dict[str, Any]:
        serial = device["did"]
        keys = [point["k"] for point in device["points"]]
        self.read.append((serial, keys))
        online = serial not in self.offline
        values = self.values if serial == GATEWAY else self.breakers.get(serial, {})
        if "RemoteLock" in values:
            values = {**values, "RemoteLock": 0}
        return {
            "did": serial,
            "online": int(online),
            "points": [
                {"k": key if key in values else None, "v": values.get(key)}
                if online
                else {"k": key, "v": None}
                for key in keys
            ],
        }

    def _set(self, device: dict[str, Any]) -> dict[str, Any]:
        serial = device["did"]
        online = serial not in self.offline
        points = []
        for point in device["points"]:
            key, value = point["k"], point["v"]
            accepted = online and not self.reject
            if accepted:
                self.written.append((serial, key, value))
                if key == "Ctrl" and not self.stuck:
                    self.breakers[serial].update(
                        {
                            1: {"swStat": 0},
                            2: {"swStat": 1},
                            3: {"RemoteLock": 0},
                            5: {"RemoteLock": 1},
                        }.get(value, {})
                    )
            points.append({"k": key, "v": value if accepted else None})
        return {"did": serial, "online": int(online), "points": points}
