"""Serial protocols of the Meinberg UA509T TGP radio clock.

Two fixed output modes exist (selected by the MODE pin, shown by the front LEDs):

* Alcatel 1000 S12 - 600 bps, 8 data bits, odd parity, 1 stop bit
      <STX> x w hhmmss ttmmjj <LF> <CR> <ETX>                  (18 bytes)

* Siemens EWSD     - 2400 bps, 8 data bits, no parity, 2 stop bits
      <SYN|ACK> DC xx ssmmhh ttmmjj w 0 yy <EOT>               (22 bytes)
      <ENQ> SIE:D? <EOT>      request time telegram  -> reply starts with <ACK>
      <ENQ> SIE:T? <EOT>      request test data      -> <ACK> DC xxxxxx <EOT>
"""

from __future__ import annotations

import datetime as _dt
import time
from dataclasses import dataclass, field
from enum import Enum
from functools import reduce
from typing import Callable

# --------------------------------------------------------------------------
# Control characters
# --------------------------------------------------------------------------
STX = 0x02
ETX = 0x03
EOT = 0x04
ENQ = 0x05
ACK = 0x06
LF = 0x0A
CR = 0x0D
SYN = 0x16

CONTROL_NAMES = {
    0x00: "NUL", 0x01: "SOH", STX: "STX", ETX: "ETX", EOT: "EOT", ENQ: "ENQ",
    ACK: "ACK", 0x07: "BEL", 0x08: "BS", 0x09: "HT", LF: "LF", 0x0B: "VT",
    0x0C: "FF", CR: "CR", 0x0E: "SO", 0x0F: "SI", 0x10: "DLE", 0x11: "DC1",
    0x12: "DC2", 0x13: "DC3", 0x14: "DC4", 0x15: "NAK", SYN: "SYN",
    0x17: "ETB", 0x18: "CAN", 0x19: "EM", 0x1A: "SUB", 0x1B: "ESC",
    0x1C: "FS", 0x1D: "GS", 0x1E: "RS", 0x1F: "US", 0x7F: "DEL",
}

WEEKDAYS_DE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WEEKDAYS_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag",
                 "Samstag", "Sonntag"]


def render_bytes(data: bytes) -> str:
    """Readable form of a byte string, control characters as <NAME>."""
    out = []
    for b in data:
        if b in CONTROL_NAMES:
            out.append(f"<{CONTROL_NAMES[b]}>")
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
        else:
            out.append(f"<{b:02X}h>")
    return "".join(out)


def hex_bytes(data: bytes) -> str:
    """Space separated hexadecimal dump of `data`, e.g. ``02 31 0A``."""
    return " ".join(f"{b:02X}" for b in data)


class Mode(str, Enum):
    """Serial output mode of the clock (selected by the MODE pin of the board)."""
    EWSD = "ewsd"
    S12 = "s12"

    @property
    def label(self) -> str:
        """Human readable name of the mode."""
        return "EWSD" if self is Mode.EWSD else "Alcatel 1000 S12"


@dataclass(frozen=True)
class SerialSettings:
    """Fixed serial line parameters of one mode."""
    baudrate: int
    bytesize: int
    parity: str          # pyserial parity constant: "N", "O", "E"
    stopbits: float

    @property
    def bits_per_char(self) -> int:
        """Bits on the wire per character: start + data + parity + stop."""
        return 1 + self.bytesize + (0 if self.parity == "N" else 1) + int(self.stopbits)

    def describe(self) -> str:
        """Short notation such as ``2400 8N2``."""
        return f"{self.baudrate} {self.bytesize}{self.parity}{self.stopbits:g}"


SERIAL_SETTINGS = {
    Mode.S12: SerialSettings(600, 8, "O", 1),
    Mode.EWSD: SerialSettings(2400, 8, "N", 2),
}

S12_FRAME_LEN = 18
EWSD_FRAME_LEN = 22
EWSD_TEST_LEN = 10
EWSD_QUERY_LEN = 8

QUERY_DATA = bytes([ENQ]) + b"SIE:D?" + bytes([EOT])
QUERY_TEST = bytes([ENQ]) + b"SIE:T?" + bytes([EOT])


def frame_duration(mode: Mode, length: int) -> float:
    """Time on the wire for `length` characters in `mode`, in seconds."""
    s = SERIAL_SETTINGS[mode]
    return length * s.bits_per_char / s.baudrate


# --------------------------------------------------------------------------
# Status bytes
# --------------------------------------------------------------------------
class SyncState(str, Enum):
    """Synchronisation state reported in the status byte."""
    RADIO_HIGH = "Funkbetrieb, hochgenau"
    RADIO_NORMAL = "Funkbetrieb, normal"
    QUARTZ = "Quarzbetrieb (Freilauf)"
    INVALID = "Uhrzeit/Datum ungültig"
    UNKNOWN = "unbekannt"


@dataclass
class StatusBit:
    """One row of the decoded status table."""
    bits: str            # e.g. "7-6" or "4"
    value: str           # raw bit value(s), e.g. "10"
    meaning: str
    active: bool = True  # False for unused / reserve bits


@dataclass
class StatusInfo:
    """Decoded status byte.

    `rows` holds the bit-by-bit interpretation in the order of the manual's
    table; the remaining attributes are the derived summary.
    """
    raw: int | None
    rows: list[StatusBit] = field(default_factory=list)
    sync: SyncState = SyncState.UNKNOWN
    summer: bool | None = None           # True MESZ, False MEZ, None unknown
    dst_announcement: bool = False
    leap_announcement: bool = False
    dst_switch: bool = False             # EWSD bit 0
    valid: bool = False
    error: str | None = None

    @property
    def zone(self) -> str:
        """``MESZ``, ``MEZ`` or ``?`` if the status does not tell."""
        if self.summer is None:
            return "?"
        return "MESZ" if self.summer else "MEZ"


def _bit(v: int, n: int) -> int:
    """Value (0/1) of bit `n` of `v`."""
    return (v >> n) & 1


def decode_ewsd_status(v: int) -> StatusInfo:
    """Decode the EWSD status byte (transmitted as two hex digits `xx`).

    Bits 7-6: 11 radio/high accuracy, 10 radio/normal accuracy, 01 quartz,
    00 invalid.  Bit 5: summer time.  Bit 4: leap second announced.
    Bit 3: DST change announced.  Bit 2: reserve.  Bit 1: undefined.
    Bit 0: DST change performed (by DCF77).
    """
    info = StatusInfo(raw=v)
    b76 = (v >> 6) & 3
    info.sync = {3: SyncState.RADIO_HIGH, 2: SyncState.RADIO_NORMAL,
                 1: SyncState.QUARTZ, 0: SyncState.INVALID}[b76]
    sync_text = {3: "Funkbetrieb mit hoher Genauigkeit",
                 2: "Funkbetrieb mit einfacher Genauigkeit",
                 1: "Quarzbetrieb", 0: "Uhren-Daten ungültig"}[b76]
    info.valid = b76 != 0
    info.summer = bool(_bit(v, 5))
    info.leap_announcement = bool(_bit(v, 4))
    info.dst_announcement = bool(_bit(v, 3))
    info.dst_switch = bool(_bit(v, 0))
    info.rows = [
        StatusBit("7-6", f"{b76:02b}", sync_text),
        StatusBit("5", str(_bit(v, 5)),
                  "Sommerzeit (DT)" if _bit(v, 5) else "Winterzeit (ST)"),
        StatusBit("4", str(_bit(v, 4)),
                  "Ankündigung einer Schaltsekunde" if _bit(v, 4) else "keine Schaltsekunden-Ankündigung"),
        StatusBit("3", str(_bit(v, 3)),
                  "Ankündigung einer DT-/ST-Umschaltung" if _bit(v, 3) else "keine Umschalt-Ankündigung"),
        StatusBit("2", str(_bit(v, 2)), "Reserve", active=False),
        StatusBit("1", str(_bit(v, 1)), "nicht definiert", active=False),
        StatusBit("0", str(_bit(v, 0)),
                  "DT-/ST-Umschaltung (durch DCF77)" if _bit(v, 0) else "keine Umschaltung"),
    ]
    return info


def decode_s12_status(v: int) -> StatusInfo:
    """Decode the S12 status character exactly as the manual's table lists it.

    Bits 7-6 form a four-way field (11 no announcement, 10 announcement
    hour, 01 winter time, 00 summer time).  Bit 5 set means invalid; if
    clear, bit 4 selects normal (1) or high (0) accuracy.
    """
    info = StatusInfo(raw=v)
    b76 = (v >> 6) & 3
    text76 = {3: "keine Ankündigungsstunde", 2: "Ankündigungsstunde (SZ-WZ-SZ)",
              1: "Winterzeit (WZ)", 0: "Sommerzeit (SZ)"}[b76]
    if b76 == 1:
        info.summer = False
    elif b76 == 0:
        info.summer = True
    info.dst_announcement = b76 == 2
    invalid = bool(_bit(v, 5))
    normal = bool(_bit(v, 4))
    info.valid = not invalid
    if invalid:
        info.sync = SyncState.INVALID
    else:
        info.sync = SyncState.RADIO_NORMAL if normal else SyncState.RADIO_HIGH
    info.rows = [
        StatusBit("7-6", f"{b76:02b}", text76),
        StatusBit("5", str(_bit(v, 5)), "Uhrzeit/Datum ungültig" if invalid else "Quarzbetrieb (gültig)"),
        StatusBit("4", str(_bit(v, 4)), "Funkbetrieb, normal" if normal else "Funkbetrieb, hochgenau"),
        StatusBit("3-0", f"{v & 0x0F:04b}", "nicht definiert", active=False),
    ]
    return info


# --------------------------------------------------------------------------
# EWSD checksum
# --------------------------------------------------------------------------
# The manual only says "yy Prüfsumme" without defining the algorithm.  We
# therefore check a set of common variants and report which one matched.
def _xor(d: bytes) -> int:
    """XOR of all bytes."""
    return reduce(lambda a, b: a ^ b, d, 0)


def _sum(d: bytes) -> int:
    """Sum of all bytes modulo 256."""
    return sum(d) & 0xFF


def _neg(d: bytes) -> int:
    """Two's complement of the byte sum, modulo 256."""
    return (-sum(d)) & 0xFF


@dataclass(frozen=True)
class ChecksumAlgo:
    """One candidate EWSD checksum algorithm.

    The checksum covers the bytes from 'D' up to and including the fixed '0'
    (frame[1:19]); variants with `include_start` also cover the start
    character (frame[0:19]).
    """
    name: str
    description: str
    func: Callable[[bytes], int]
    include_start: bool

    def compute(self, frame: bytes) -> int:
        """`frame` is the complete 22-byte telegram."""
        data = frame[0:19] if self.include_start else frame[1:19]
        return self.func(data)


CHECKSUM_ALGOS: dict[str, ChecksumAlgo] = {a.name: a for a in [
    ChecksumAlgo("xor", "XOR über 'DC'..'0'", _xor, False),
    ChecksumAlgo("sum", "Summe mod 256 über 'DC'..'0'", _sum, False),
    ChecksumAlgo("neg", "Zweierkomplement der Summe über 'DC'..'0'", _neg, False),
    ChecksumAlgo("xor-start", "XOR inkl. Startzeichen", _xor, True),
    ChecksumAlgo("sum-start", "Summe mod 256 inkl. Startzeichen", _sum, True),
    ChecksumAlgo("neg-start", "Zweierkomplement inkl. Startzeichen", _neg, True),
]}
DEFAULT_CHECKSUM = "xor"


def parse_hex2(raw: bytes) -> int | None:
    """Parse two ASCII hex digits; return None if they are not valid hex."""
    try:
        return int(raw.decode("ascii"), 16)
    except (UnicodeDecodeError, ValueError):
        return None


class ChecksumChecker:
    """Checks the EWSD checksum.

    mode 'auto' tries every known algorithm and keeps the first one that
    matches; 'none' disables the check; any key of CHECKSUM_ALGOS forces it.
    """

    def __init__(self, mode: str = "auto"):
        """Create a checker; see the class docstring for `mode`."""
        if mode not in ("auto", "none") and mode not in CHECKSUM_ALGOS:
            raise ValueError(f"unknown checksum mode {mode!r}")
        self.mode = mode
        self.locked: ChecksumAlgo | None = CHECKSUM_ALGOS.get(mode)

    def check(self, frame: bytes) -> tuple[bool | None, str]:
        """Check the checksum of a complete 22-byte EWSD frame.

        Returns ``(result, algorithm)`` where result is True (match), False
        (mismatch with a known algorithm) or None (not checked / no algorithm
        identified yet).
        """
        if self.mode == "none":
            return None, "deaktiviert"
        received = parse_hex2(frame[19:21])
        if received is None:
            return False, "nicht hexadezimal"
        if self.locked:
            ok = self.locked.compute(frame) == received
            return ok, self.locked.name
        for algo in CHECKSUM_ALGOS.values():
            if algo.compute(frame) == received:
                self.locked = algo
                return True, algo.name
        return None, "Algorithmus unbekannt"


# --------------------------------------------------------------------------
# Decoded telegrams
# --------------------------------------------------------------------------
class Kind(str, Enum):
    """What a decoded frame is."""
    TIME = "time"          # periodic or answer time telegram
    TEST = "test"          # EWSD test answer
    QUERY = "query"        # EWSD ENQ query (seen when emulating the clock)


@dataclass
class Telegram:
    """A decoded frame with all fields, derived values and detected errors.

    Numeric fields are None when the corresponding characters are not
    digits.  `clock_time` is the naive local (MEZ/MESZ) time of the clock
    and is only set when the telegram passed all plausibility checks.
    """
    mode: Mode
    kind: Kind
    raw: bytes
    rx_time: float = field(default_factory=time.time)
    start: str = ""                       # SYN / ACK / STX / ENQ
    status: StatusInfo | None = None
    status_raw: bytes = b""
    hour: int | None = None
    minute: int | None = None
    second: int | None = None
    day: int | None = None
    month: int | None = None
    year: int | None = None               # full year (2000 + jj)
    weekday: int | None = None            # 1..7, 1 = Monday
    clock_time: _dt.datetime | None = None  # naive local clock time
    leap_second: bool = False
    weekday_ok: bool | None = None
    checksum_raw: bytes = b""
    checksum_ok: bool | None = None
    checksum_algo: str = ""
    fixed_zero_ok: bool | None = None     # EWSD: the '0' after weekday
    test_data: bytes = b""
    query: str = ""                       # 'D' or 'T'
    errors: list[str] = field(default_factory=list)

    @property
    def is_answer(self) -> bool:
        """True for an EWSD telegram sent in reply to a query (start ACK)."""
        return self.start == "ACK"

    @property
    def ok(self) -> bool:
        """True if no errors were found (an unchecked checksum counts as ok)."""
        return not self.errors and self.checksum_ok is not False

    def fields(self) -> list[tuple[str, str, str]]:
        """(name, raw text, interpretation) rows for display."""
        def num(v, w=2):
            """Zero padded number, or dashes if the value is missing."""
            return "--" if v is None else f"{v:0{w}d}"

        rows: list[tuple[str, str, str]] = [("Start", f"<{self.start}>", {
            "SYN": "sekündliches Telegramm", "ACK": "Antwort auf Anfrage",
            "STX": "Start-of-Text", "ENQ": "Anfrage"}.get(self.start, ""))]
        if self.kind is Kind.TEST:
            rows.append(("Kennung", "DC", "DCF77"))
            rows.append(("Testdaten", render_bytes(self.test_data), hex_bytes(self.test_data)))
            return rows
        if self.kind is Kind.QUERY:
            rows.append(("Anfrage", render_bytes(self.raw[1:-1]),
                         {"D": "Uhrendaten", "T": "Testdaten"}.get(self.query, "?")))
            return rows
        if self.mode is Mode.EWSD:
            rows.append(("Kennung", "DC", "DCF77"))
        st = f"{self.status.raw:02X}h / {self.status.raw:08b}b" if self.status and self.status.raw is not None else "?"
        rows.append(("Status", render_bytes(self.status_raw), st))
        rows.append(("Uhrzeit", f"{num(self.hour)}:{num(self.minute)}:{num(self.second)}",
                     "Schaltsekunde" if self.leap_second else ""))
        rows.append(("Datum", f"{num(self.day)}.{num(self.month)}.{num(self.year % 100 if self.year else None)}",
                     f"{num(self.year, 4)}" if self.year else ""))
        wd = (WEEKDAYS_LONG[self.weekday - 1] if self.weekday and 1 <= self.weekday <= 7 else "?")
        wd_note = "" if self.weekday_ok in (None, True) else " (passt nicht zum Datum)"
        rows.append(("Wochentag", num(self.weekday, 1), wd + wd_note))
        if self.mode is Mode.EWSD:
            rows.append(("Festwert", chr(self.raw[18]) if len(self.raw) > 18 else "?",
                         "ok" if self.fixed_zero_ok else "erwartet '0'"))
            cs = {True: "ok", False: "FEHLER", None: "nicht geprüft"}[self.checksum_ok]
            rows.append(("Prüfsumme", render_bytes(self.checksum_raw), f"{cs} ({self.checksum_algo})"))
        rows.append(("Ende", "<LF><CR><ETX>" if self.mode is Mode.S12 else "<EOT>", ""))
        return rows


def _digits(raw: bytes) -> int | None:
    """Integer value of an all-digit ASCII field, otherwise None."""
    if len(raw) and all(0x30 <= b <= 0x39 for b in raw):
        return int(raw)
    return None


def _fill_time(t: Telegram, hh: bytes, mi: bytes, ss: bytes,
               dd: bytes, mo: bytes, yy: bytes, wd: bytes) -> None:
    """Decode the time/date fields into `t` and run the plausibility checks.

    Checks: digits only, value ranges, existing calendar date, weekday
    matching the date.  A second value of 60 is accepted as leap second.
    """
    t.hour, t.minute, t.second = _digits(hh), _digits(mi), _digits(ss)
    t.day, t.month = _digits(dd), _digits(mo)
    jj = _digits(yy)
    t.year = None if jj is None else 2000 + jj
    t.weekday = _digits(wd)
    names = ["Stunde", "Minute", "Sekunde", "Tag", "Monat", "Jahr", "Wochentag"]
    for name, v in zip(names, [t.hour, t.minute, t.second, t.day, t.month, jj, t.weekday]):
        if v is None:
            t.errors.append(f"{name}: keine Ziffern")
    if t.errors:
        return
    if not (0 <= t.hour <= 23):
        t.errors.append(f"Stunde außerhalb 00..23: {t.hour}")
    if not (0 <= t.minute <= 59):
        t.errors.append(f"Minute außerhalb 00..59: {t.minute}")
    if not (0 <= t.second <= 60):
        t.errors.append(f"Sekunde außerhalb 00..60: {t.second}")
    if not (1 <= t.weekday <= 7):
        t.errors.append(f"Wochentag außerhalb 1..7: {t.weekday}")
    t.leap_second = t.second == 60
    try:
        date = _dt.date(t.year, t.month, t.day)
    except ValueError as exc:
        t.errors.append(f"ungültiges Datum: {exc}")
        return
    if t.errors:
        return
    t.weekday_ok = date.isoweekday() == t.weekday
    if not t.weekday_ok:
        t.errors.append(f"Wochentag {t.weekday} passt nicht zu {date.isoformat()}")
    # A leap second (:60) is represented as :59 plus one second.
    base = _dt.datetime(t.year, t.month, t.day, t.hour, t.minute, min(t.second, 59))
    t.clock_time = base + _dt.timedelta(seconds=1) if t.leap_second else base


def parse_s12(frame: bytes, rx_time: float | None = None) -> Telegram:
    """Decode an 18-byte Alcatel 1000 S12 telegram."""
    t = Telegram(Mode.S12, Kind.TIME, frame, start="STX")
    if rx_time is not None:
        t.rx_time = rx_time
    if len(frame) != S12_FRAME_LEN or frame[0] != STX or frame[15:] != bytes([LF, CR, ETX]):
        t.errors.append("Rahmenfehler")
        return t
    t.status_raw = frame[1:2]
    t.status = decode_s12_status(frame[1])
    _fill_time(t, frame[3:5], frame[5:7], frame[7:9], frame[9:11], frame[11:13],
               frame[13:15], frame[2:3])
    return t


def parse_ewsd(frame: bytes, checker: ChecksumChecker | None = None,
               rx_time: float | None = None) -> Telegram:
    """Decode a 22-byte EWSD time telegram (periodic SYN or answer ACK).

    `checker` keeps the state of the checksum algorithm detection; pass the
    same instance for every telegram of one stream.
    """
    start = {SYN: "SYN", ACK: "ACK"}.get(frame[0] if frame else -1, "?")
    t = Telegram(Mode.EWSD, Kind.TIME, frame, start=start)
    if rx_time is not None:
        t.rx_time = rx_time
    if (len(frame) != EWSD_FRAME_LEN or start == "?" or frame[1:3] != b"DC"
            or frame[21] != EOT):
        t.errors.append("Rahmenfehler")
        return t
    t.status_raw = frame[3:5]
    sv = parse_hex2(frame[3:5])
    if sv is None:
        t.status = StatusInfo(raw=None, error="Status nicht hexadezimal")
        t.errors.append("Status nicht hexadezimal")
    else:
        t.status = decode_ewsd_status(sv)
    # ss mm hh tt mm jj w
    _fill_time(t, frame[9:11], frame[7:9], frame[5:7], frame[11:13], frame[13:15],
               frame[15:17], frame[17:18])
    t.fixed_zero_ok = frame[18] == ord("0")
    if not t.fixed_zero_ok:
        t.errors.append(f"Festwert an Pos. 19 ist {render_bytes(frame[18:19])}, erwartet '0'")
    t.checksum_raw = frame[19:21]
    t.checksum_ok, t.checksum_algo = (checker or ChecksumChecker()).check(frame)
    if t.checksum_ok is False:
        t.errors.append("Prüfsummenfehler")
    return t


def parse_ewsd_test(frame: bytes, rx_time: float | None = None) -> Telegram:
    """Decode the 10-byte EWSD test answer ``<ACK>DCxxxxxx<EOT>``."""
    t = Telegram(Mode.EWSD, Kind.TEST, frame, start="ACK")
    if rx_time is not None:
        t.rx_time = rx_time
    if len(frame) != EWSD_TEST_LEN or frame[0] != ACK or frame[1:3] != b"DC" or frame[9] != EOT:
        t.errors.append("Rahmenfehler")
    t.test_data = frame[3:9]
    return t


def parse_ewsd_query(frame: bytes, rx_time: float | None = None) -> Telegram:
    """Decode an 8-byte EWSD query (``SIE:D?`` or ``SIE:T?``)."""
    t = Telegram(Mode.EWSD, Kind.QUERY, frame, start="ENQ")
    if rx_time is not None:
        t.rx_time = rx_time
    if frame in (QUERY_DATA, QUERY_TEST):
        t.query = chr(frame[5])
    else:
        t.errors.append("unbekannte Anfrage")
    return t


# --------------------------------------------------------------------------
# Telegram builders (used by the emulator and the tests)
# --------------------------------------------------------------------------
def build_s12(t: _dt.datetime, status: int, leap_second: bool = False) -> bytes:
    """Build an S12 telegram for local time `t` with the given status byte."""
    sec = 60 if leap_second else t.second
    body = (bytes([status & 0xFF]) + f"{t.isoweekday()}{t.hour:02d}{t.minute:02d}{sec:02d}"
            f"{t.day:02d}{t.month:02d}{t.year % 100:02d}".encode("ascii"))
    return bytes([STX]) + body + bytes([LF, CR, ETX])


def build_ewsd(t: _dt.datetime, status: int, answer: bool = False,
               checksum: str = DEFAULT_CHECKSUM, leap_second: bool = False) -> bytes:
    """Build an EWSD time telegram for local time `t`.

    `answer=True` uses ACK as start character (reply to SIE:D?), otherwise
    SYN (periodic).  `checksum` selects the algorithm from CHECKSUM_ALGOS.
    """
    sec = 60 if leap_second else t.second
    start = ACK if answer else SYN
    body = (f"DC{status & 0xFF:02X}{sec:02d}{t.minute:02d}{t.hour:02d}"
            f"{t.day:02d}{t.month:02d}{t.year % 100:02d}{t.isoweekday()}0").encode("ascii")
    frame = bytes([start]) + body + b"00" + bytes([EOT])
    cs = CHECKSUM_ALGOS[checksum].compute(frame)
    return frame[:19] + f"{cs:02X}".encode("ascii") + bytes([EOT])


def build_ewsd_test(data: bytes = b"000000") -> bytes:
    """Build the EWSD test answer; `data` is padded/truncated to six bytes."""
    data = (data + b"000000")[:6]
    return bytes([ACK]) + b"DC" + data + bytes([EOT])


def build_s12_status(summer: bool, announcement: bool, sync: SyncState) -> int:
    """Compose an S12 status byte (inverse of `decode_s12_status`)."""
    if announcement:
        b76 = 2
    else:
        b76 = 0 if summer else 1
    v = b76 << 6
    if sync is SyncState.INVALID:
        v |= 1 << 5
    elif sync in (SyncState.RADIO_NORMAL, SyncState.QUARTZ):
        v |= 1 << 4
    return v


def build_ewsd_status(sync: SyncState, summer: bool, leap_ann: bool = False,
                      dst_ann: bool = False, dst_switch: bool = False) -> int:
    """Compose an EWSD status byte (inverse of `decode_ewsd_status`)."""
    b76 = {SyncState.RADIO_HIGH: 3, SyncState.RADIO_NORMAL: 2,
           SyncState.QUARTZ: 1, SyncState.INVALID: 0}.get(sync, 0)
    return (b76 << 6) | (summer << 5) | (leap_ann << 4) | (dst_ann << 3) | int(dst_switch)


# --------------------------------------------------------------------------
# Stream decoder
# --------------------------------------------------------------------------
@dataclass
class Junk:
    """Bytes that could not be assigned to any telegram."""
    raw: bytes
    rx_time: float = field(default_factory=time.time)
    reason: str = "unerwartete Daten"


class StreamDecoder:
    """Splits a byte stream into telegrams.

    Framing is length-based because the S12 status byte can take any value,
    including STX/ETX.  Partial frames older than `gap_timeout` are dropped.

    With `clock_side=True` the decoder parses what a clock receives (EWSD
    queries) instead of what it sends.
    """

    def __init__(self, mode: Mode, checksum: str = "auto", clock_side: bool = False,
                 gap_timeout: float = 0.3):
        """Create a decoder for `mode`.

        `checksum` is passed to `ChecksumChecker`; `gap_timeout` is the silence in
        seconds after which an incomplete frame is discarded.
        """
        self.mode = mode
        self.clock_side = clock_side
        self.checker = ChecksumChecker(checksum)
        self.gap_timeout = gap_timeout
        self.buf = bytearray()
        self.last_rx = 0.0

    def reset(self) -> None:
        """Drop any buffered partial frame."""
        self.buf.clear()

    def feed(self, data: bytes, now: float | None = None) -> list[Telegram | Junk]:
        """Append received bytes and return all complete frames and junk runs.

        `now` is the receive time stamp (default: current time); it is stored
        in each returned item and used for the gap timeout.
        """
        now = time.time() if now is None else now
        out: list[Telegram | Junk] = []
        if self.buf and now - self.last_rx > self.gap_timeout:
            out.append(Junk(bytes(self.buf), now, "unvollständiges Telegramm (Timeout)"))
            self.buf.clear()
        self.last_rx = now
        self.buf.extend(data)
        junk = bytearray()
        while self.buf:
            res = self._try_frame(now)
            if res is None:            # need more data
                break
            if res is False:           # not a frame start, skip one byte
                junk.append(self.buf.pop(0))
                continue
            if junk:
                out.append(Junk(bytes(junk), now))
                junk.clear()
            out.append(res)
        if junk:
            out.append(Junk(bytes(junk), now))
        return out

    def _take(self, n: int) -> bytes:
        """Remove and return the first `n` buffered bytes."""
        frame = bytes(self.buf[:n])
        del self.buf[:n]
        return frame

    def _try_frame(self, now: float):
        """Try to decode a frame at the start of the buffer.

        Returns a parsed item, None if more data is needed, or False if the
        first byte cannot start a valid frame and must be skipped.
        """
        b = self.buf
        first = b[0]
        if self.clock_side:
            if self.mode is Mode.EWSD and first == ENQ:
                if len(b) < EWSD_QUERY_LEN:
                    return None
                if b[EWSD_QUERY_LEN - 1] == EOT:
                    return parse_ewsd_query(self._take(EWSD_QUERY_LEN), now)
            return False

        if self.mode is Mode.S12:
            if first != STX:
                return False
            if len(b) < S12_FRAME_LEN:
                return None
            if b[15:18] == bytes([LF, CR, ETX]):
                return parse_s12(self._take(S12_FRAME_LEN), now)
            return False

        if first not in (SYN, ACK):
            return False
        if len(b) >= 2 and b[1] != ord("D"):
            return False
        if len(b) >= 3 and b[2] != ord("C"):
            return False
        if first == ACK:
            if len(b) < EWSD_TEST_LEN:
                return None
            if b[EWSD_TEST_LEN - 1] == EOT:
                return parse_ewsd_test(self._take(EWSD_TEST_LEN), now)
        if len(b) < EWSD_FRAME_LEN:
            return None
        if b[EWSD_FRAME_LEN - 1] == EOT:
            return parse_ewsd(self._take(EWSD_FRAME_LEN), self.checker, now)
        return False
