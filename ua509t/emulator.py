"""Clock-side emulation of the UA509T (both output modes)."""

from __future__ import annotations

import datetime as _dt
import time

from .protocol import (
    DEFAULT_CHECKSUM, Kind, Mode, StreamDecoder, SyncState, build_ewsd,
    build_ewsd_status, build_ewsd_test, build_s12, build_s12_status,
)

try:
    from zoneinfo import ZoneInfo
    BERLIN = ZoneInfo("Europe/Berlin")
except Exception:  # pragma: no cover - missing tzdata
    BERLIN = None


def berlin_now(ts: float | None = None) -> _dt.datetime:
    ts = time.time() if ts is None else ts
    if BERLIN is None:
        return _dt.datetime.fromtimestamp(ts).astimezone()
    return _dt.datetime.fromtimestamp(ts, BERLIN)


SIM_STATES = [SyncState.RADIO_HIGH, SyncState.RADIO_NORMAL, SyncState.QUARTZ, SyncState.INVALID]


class ClockEmulator:
    """Produces the byte stream of a UA509T and answers EWSD queries.

    Call `poll()` regularly; it returns the bytes the clock would send since
    the last call.  Bytes received from the host go to `receive()`.
    """

    def __init__(self, mode: Mode, checksum: str = DEFAULT_CHECKSUM,
                 test_data: bytes = b"000000", periodic: bool = True):
        self.mode = mode
        self.checksum = checksum if checksum not in ("auto", "none") else DEFAULT_CHECKSUM
        self.test_data = test_data
        self.periodic = periodic
        self.sync = SyncState.RADIO_HIGH
        self.dst_announcement = False
        self.leap_announcement = False
        self.corrupt_next = False
        self._last_second: int | None = None
        self._out = bytearray()
        self._rx = StreamDecoder(mode, clock_side=True)
        self.queries_answered = 0

    # -- state ---------------------------------------------------------
    def cycle_sync(self) -> SyncState:
        self.sync = SIM_STATES[(SIM_STATES.index(self.sync) + 1) % len(SIM_STATES)]
        return self.sync

    def status_byte(self, now: _dt.datetime) -> int:
        summer = bool(now.dst())
        if self.mode is Mode.S12:
            return build_s12_status(summer, self.dst_announcement, self.sync)
        return build_ewsd_status(self.sync, summer, self.leap_announcement, self.dst_announcement)

    def telegram(self, now: _dt.datetime, answer: bool = False) -> bytes:
        now = now.replace(microsecond=0)
        st = self.status_byte(now)
        if self.mode is Mode.S12:
            frame = build_s12(now, st)
        else:
            frame = build_ewsd(now, st, answer=answer, checksum=self.checksum)
        if self.corrupt_next:
            self.corrupt_next = False
            b = bytearray(frame)
            b[7] ^= 0x01            # flip a bit inside the time digits
            frame = bytes(b)
        return frame

    # -- I/O -----------------------------------------------------------
    def poll(self, ts: float | None = None) -> bytes:
        ts = time.time() if ts is None else ts
        sec = int(ts)
        if self._last_second is None:
            # Like the real clock, the first telegram goes out on a second mark.
            self._last_second = sec
        elif self.periodic and sec != self._last_second:
            self._last_second = sec
            self._out += self.telegram(berlin_now(sec))
        out = bytes(self._out)
        self._out.clear()
        return out

    def receive(self, data: bytes, ts: float | None = None) -> None:
        ts = time.time() if ts is None else ts
        for ev in self._rx.feed(data, ts):
            if getattr(ev, "kind", None) is not Kind.QUERY or ev.errors:
                continue
            self.queries_answered += 1
            if ev.query == "D":
                self._out += self.telegram(berlin_now(ts), answer=True)
            elif ev.query == "T":
                self._out += build_ewsd_test(self.test_data)
