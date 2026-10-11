"""Transport (serial port or built-in simulator) and the receive thread."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass

from .emulator import ClockEmulator
from .protocol import SERIAL_SETTINGS, Junk, Mode, StreamDecoder, Telegram


class Transport:
    """Byte channel to the clock.

    Subclasses provide `read` and `write`; `open` and `close` are optional.
    `read` must return within a few tens of milliseconds (possibly with an
    empty result) so the receive thread can notice a stop request.
    """

    name = "?"
    instant = False          # True when data has no wire delay (simulator)

    def open(self) -> None:
        """Acquire the underlying resource; raise on failure."""

    def close(self) -> None:
        """Release the underlying resource; must be safe to call twice."""

    def read(self) -> bytes:
        """Return the bytes received since the last call (may be empty)."""
        raise NotImplementedError

    def write(self, data: bytes) -> None:
        """Send `data` to the clock."""
        raise NotImplementedError


class SerialTransport(Transport):
    """Real serial port opened with the fixed parameters of the selected mode."""
    def __init__(self, port: str, mode: Mode, rtscts: bool = False):
        """Prepare (but do not open) `port` for `mode`; `rtscts` enables hardware flow control."""
        self.port = port
        self.mode = mode
        self.rtscts = rtscts
        self.ser = None
        self.name = f"{port} ({SERIAL_SETTINGS[mode].describe()})"

    def open(self) -> None:
        """Open the port.  Without RTS/CTS flow control RTS and DTR are asserted."""
        import serial
        s = SERIAL_SETTINGS[self.mode]
        self.ser = serial.Serial(
            self.port, baudrate=s.baudrate, bytesize=s.bytesize, parity=s.parity,
            stopbits=s.stopbits, timeout=0.02, rtscts=self.rtscts)
        # The clock's CTS input must see "ready" or it may hold back data.
        if not self.rtscts:
            self.ser.rts = True
            self.ser.dtr = True

    def close(self) -> None:
        """Close the port if it is open."""
        if self.ser:
            self.ser.close()
            self.ser = None

    def read(self) -> bytes:
        """Return all waiting bytes, or wait up to the read timeout for one byte."""
        n = self.ser.in_waiting
        return self.ser.read(n or 1)

    def write(self, data: bytes) -> None:
        """Write `data` and wait until it has left the output buffer."""
        self.ser.write(data)
        self.ser.flush()

    def modem_lines(self) -> dict[str, bool]:
        """Current state of the CTS, DSR and RTS lines (empty if unavailable)."""
        if not self.ser:
            return {}
        try:
            return {"CTS": self.ser.cts, "DSR": self.ser.dsr, "RTS": self.ser.rts}
        except OSError:
            return {}


class SimTransport(Transport):
    """In-process transport backed by a `ClockEmulator`; needs no hardware."""
    instant = True

    def __init__(self, mode: Mode, checksum: str):
        """Create a simulated clock for `mode` using the EWSD `checksum` algorithm."""
        self.emulator = ClockEmulator(mode, checksum)
        self.name = f"Simulator ({SERIAL_SETTINGS[mode].describe()})"

    def read(self) -> bytes:
        """Sleep briefly, then return whatever the emulator has produced."""
        time.sleep(0.01)
        return self.emulator.poll()

    def write(self, data: bytes) -> None:
        """Hand `data` to the emulator as if it had arrived on its serial input."""
        self.emulator.receive(data)


@dataclass
class RxEvent:
    """A decoded telegram or a run of unassignable bytes."""
    item: Telegram | Junk


@dataclass
class TxEvent:
    """Bytes that were sent to the clock at time `ts`."""
    data: bytes
    ts: float


@dataclass
class ErrorEvent:
    """An I/O problem (open, read or write failure)."""
    message: str
    ts: float


@dataclass
class RawEvent:
    """Raw bytes as read from the transport (used for byte counters)."""
    data: bytes
    ts: float


class ClockLink:
    """Runs a transport in a background thread and decodes what it reads."""

    def __init__(self, transport: Transport, mode: Mode, checksum: str = "auto"):
        """Bind `transport` to a stream decoder for `mode`; nothing is opened yet."""
        self.transport = transport
        self.mode = mode
        self.decoder = StreamDecoder(mode, checksum)
        self.events: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.connected = False

    def start(self) -> None:
        """Open the transport and start the receive thread.

        On failure an `ErrorEvent` is queued and the link stays disconnected.
        """
        try:
            self.transport.open()
            self.connected = True
        except Exception as exc:
            self.events.put(ErrorEvent(f"Öffnen fehlgeschlagen: {exc}", time.time()))
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the receive thread and close the transport."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        try:
            self.transport.close()
        finally:
            self.connected = False

    def send(self, data: bytes) -> None:
        """Write `data` to the clock and queue a `TxEvent` (or an `ErrorEvent`)."""
        if not self.connected:
            self.events.put(ErrorEvent("nicht verbunden", time.time()))
            return
        try:
            with self._lock:
                self.transport.write(data)
            self.events.put(TxEvent(data, time.time()))
        except Exception as exc:
            self.events.put(ErrorEvent(f"Senden fehlgeschlagen: {exc}", time.time()))

    def _run(self) -> None:
        """Receive loop: read, decode and queue events until stopped or an error occurs."""
        while not self._stop.is_set():
            try:
                with self._lock:
                    data = self.transport.read()
            except Exception as exc:
                self.connected = False
                self.events.put(ErrorEvent(f"Lesefehler: {exc}", time.time()))
                return
            now = time.time()
            if data:
                self.events.put(RawEvent(data, now))
            for item in self.decoder.feed(data, now) if data else self._flush(now):
                self.events.put(RxEvent(item))

    def _flush(self, now: float):
        # Drop stale partial frames even when no new data arrives.
        """Discard a stale partial frame when the line has gone quiet."""
        if self.decoder.buf and now - self.decoder.last_rx > self.decoder.gap_timeout:
            return self.decoder.feed(b"", now)
        return []
