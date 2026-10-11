"""Transport (serial port or built-in simulator) and the receive thread."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass

from .emulator import ClockEmulator
from .protocol import SERIAL_SETTINGS, Junk, Mode, StreamDecoder, Telegram


class Transport:
    name = "?"
    instant = False          # True when data has no wire delay (simulator)

    def open(self) -> None: ...
    def close(self) -> None: ...
    def read(self) -> bytes: raise NotImplementedError
    def write(self, data: bytes) -> None: raise NotImplementedError


class SerialTransport(Transport):
    def __init__(self, port: str, mode: Mode, rtscts: bool = False):
        self.port = port
        self.mode = mode
        self.rtscts = rtscts
        self.ser = None
        self.name = f"{port} ({SERIAL_SETTINGS[mode].describe()})"

    def open(self) -> None:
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
        if self.ser:
            self.ser.close()
            self.ser = None

    def read(self) -> bytes:
        n = self.ser.in_waiting
        return self.ser.read(n or 1)

    def write(self, data: bytes) -> None:
        self.ser.write(data)
        self.ser.flush()

    def modem_lines(self) -> dict[str, bool]:
        if not self.ser:
            return {}
        try:
            return {"CTS": self.ser.cts, "DSR": self.ser.dsr, "RTS": self.ser.rts}
        except OSError:
            return {}


class SimTransport(Transport):
    instant = True

    def __init__(self, mode: Mode, checksum: str):
        self.emulator = ClockEmulator(mode, checksum)
        self.name = f"Simulator ({SERIAL_SETTINGS[mode].describe()})"

    def read(self) -> bytes:
        time.sleep(0.01)
        return self.emulator.poll()

    def write(self, data: bytes) -> None:
        self.emulator.receive(data)


@dataclass
class RxEvent:
    item: Telegram | Junk


@dataclass
class TxEvent:
    data: bytes
    ts: float


@dataclass
class ErrorEvent:
    message: str
    ts: float


@dataclass
class RawEvent:
    data: bytes
    ts: float


class ClockLink:
    """Runs a transport in a background thread and decodes what it reads."""

    def __init__(self, transport: Transport, mode: Mode, checksum: str = "auto"):
        self.transport = transport
        self.mode = mode
        self.decoder = StreamDecoder(mode, checksum)
        self.events: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.connected = False

    def start(self) -> None:
        try:
            self.transport.open()
            self.connected = True
        except Exception as exc:
            self.events.put(ErrorEvent(f"Öffnen fehlgeschlagen: {exc}", time.time()))
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        try:
            self.transport.close()
        finally:
            self.connected = False

    def send(self, data: bytes) -> None:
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
        if self.decoder.buf and now - self.decoder.last_rx > self.decoder.gap_timeout:
            return self.decoder.feed(b"", now)
        return []
