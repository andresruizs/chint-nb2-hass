"""Rules of the automatic reclosing after a trip."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto
from typing import Final

from .gateway import Breaker, Fault, Point

# Read again right before reclosing, besides the state of the breaker.
RECLOSING_POINTS: Final = (Point.CHANGE_CAUSE, Point.CHANGE_TIME)

# Leakages, short circuits, tests, voluntary openings and unknown causes are left
# out: somebody has to check the circuit first.
_FAULTS: Final = frozenset(
    {
        Fault.OVERVOLTAGE,
        Fault.UNDERVOLTAGE,
        Fault.OVERLOAD,
        Fault.OVERTEMPERATURE,
        Fault.PHASE_FAILURE,
        Fault.OVERFREQUENCY,
        Fault.UNDERFREQUENCY,
    }
)
_CAUSES: Final = frozenset(fault.name.lower() for fault in _FAULTS)

# Time to wait before each attempt.
DELAYS: Final = (timedelta(seconds=30), timedelta(seconds=60), timedelta(minutes=3))
# Time to wait after a trip that follows the last attempt.
GIVE_UP_DELAY: Final = timedelta(seconds=30)
# Time without trips to consider the problem solved.
STABLE_TIME: Final = timedelta(minutes=10)


class Step(Enum):
    """What to do about a breaker that tripped."""

    RECLOSE = auto()
    GIVE_UP = auto()


def _may_reclose(breaker: Breaker) -> bool:
    """Return if the breaker is open because of a trip that allows reclosing.

    Both the active fault and the recorded cause have to agree that it is safe.
    """
    return (
        not breaker.lock_prevents_closing
        and breaker.manual_mode is not True
        and breaker.number(Point.FAULT) in _FAULTS
        and breaker.trip_cause in _CAUSES
    )


@dataclass(slots=True)
class Recloser:
    """Decide when to close a breaker again."""

    attempts: int = 0
    last_attempt: datetime | None = None
    tripped_at: datetime | None = None
    gave_up: bool = False
    # Only trips of a breaker that was seen closed count. So nothing is closed on
    # start, nor after somebody asked to open or lock it.
    hold: bool = True

    @property
    def due(self) -> datetime | None:
        """Return when the next step has to be taken."""
        if self.tripped_at is None:
            return None
        if self.attempts < len(DELAYS):
            return self.tripped_at + DELAYS[self.attempts]
        return self.tripped_at + GIVE_UP_DELAY

    def reset(self) -> None:
        """Start again, waiting to see the breaker closed."""
        self.attempts = 0
        self.last_attempt = None
        self.tripped_at = None
        self.gave_up = False
        self.hold = True

    def pause(self) -> None:
        """Do nothing until the breaker is closed again."""
        self.hold = True
        self.tripped_at = None

    def observe(self, breaker: Breaker, now: datetime) -> None:
        """Process the state of the breaker."""
        if breaker.closed:
            if self.last_attempt and now - self.last_attempt >= STABLE_TIME:
                self.attempts = 0
                self.last_attempt = None
                self.gave_up = False
            self.tripped_at = None
            self.hold = False
        elif self.hold or self.gave_up or not _may_reclose(breaker):
            self.tripped_at = None
        elif self.tripped_at is None:
            self.tripped_at = now

    def next_step(self, breaker: Breaker, now: datetime) -> Step | None:
        """Return what to do now, and count it as done."""
        self.observe(breaker, now)
        if self.due is None or now < self.due:
            return None
        self.tripped_at = None
        if self.attempts == len(DELAYS):
            self.gave_up = True
            return Step.GIVE_UP
        self.attempts += 1
        self.last_attempt = now
        return Step.RECLOSE
