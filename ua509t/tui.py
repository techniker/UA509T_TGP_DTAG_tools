"""Textual user interface for the UA509T TGP monitor."""

from __future__ import annotations

import datetime as _dt
import queue
import statistics
import time
from collections import deque
from dataclasses import dataclass, field

from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Digits, Footer, Header, RichLog, Static

from .emulator import BERLIN
from .link import (ClockLink, ErrorEvent, RawEvent, RxEvent, SerialTransport, SimTransport,
                   TxEvent)
from .protocol import (
    CHECKSUM_ALGOS, QUERY_DATA, QUERY_TEST, SERIAL_SETTINGS, WEEKDAYS_DE, WEEKDAYS_LONG,
    EWSD_FRAME_LEN, S12_FRAME_LEN, Junk, Kind, Mode, SyncState, Telegram, frame_duration,
    hex_bytes, render_bytes,
)

MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
             "September", "Oktober", "November", "Dezember"]

STALE_WARN = 2.5     # seconds without a time telegram before the clock is marked stale
STALE_LOST = 10.0


@dataclass
class Stats:
    """Counters and rolling measurements shown in the statistics panel."""
    started: float = field(default_factory=time.time)
    rx_bytes: int = 0
    tx_bytes: int = 0
    telegrams: int = 0
    good: int = 0
    periodic: int = 0
    answers: int = 0
    tests: int = 0
    frame_errors: int = 0
    checksum_errors: int = 0
    plausibility_errors: int = 0
    junk_bytes: int = 0
    queries_data: int = 0
    queries_test: int = 0
    last_interval: float | None = None
    intervals: deque = field(default_factory=lambda: deque(maxlen=60))
    offsets: deque = field(default_factory=lambda: deque(maxlen=60))
    last_periodic_rx: float | None = None


class Led(Static):
    """A front-panel style LED: off, on or blinking."""

    def __init__(self, label: str, color: str = "green", **kw):
        """Create an LED with a `label` and the `color` used when lit."""
        super().__init__(**kw)
        self.label = label
        self.color = color
        self.state = "off"       # off | on | blink | na
        self.note = ""

    def set(self, state: str, note: str = "") -> None:
        """Change state ('off', 'on', 'blink' or 'na') and the grey side note."""
        if (state, note) != (self.state, self.note):
            self.state, self.note = state, note
            self.refresh()

    def render(self) -> Text:
        """Draw the LED dot, label and note; blinking toggles every 0.5 s."""
        lit = self.state == "on" or (self.state == "blink" and int(time.monotonic() * 2) % 2 == 0)
        if self.state == "na":
            dot = Text("○ ", style="grey37")
        else:
            dot = Text("● ", style=f"bold {self.color}" if lit else "grey23")
        return Text.assemble(dot, (f"{self.label:<16}", "bold" if lit else ""),
                             (self.note, "grey50"))


class UA509TApp(App):
    """Full-screen monitor for the UA509T TGP.

    Layout: clock and front LEDs at the top, status / telegram / statistics
    panels in the middle, communication log at the bottom.  Received data is
    processed in `pump` (every 20 ms), the clock and LEDs are redrawn in
    `tick` (every 100 ms).
    """
    TITLE = "UA509T TGP"
    CSS = """
    Screen { layout: vertical; }
    #top { height: 13; }
    #clockbox { width: 3fr; border: round $accent; padding: 0 2; align: center middle; }
    #clockbox Digits { width: auto; }
    #time { color: $success; }
    #time.stale { color: $warning; }
    #time.lost { color: $error; }
    #daterow { height: 3; width: auto; }
    #weekday { width: 6; content-align: left middle; height: 3; text-style: bold; padding: 1 1 0 0; }
    #datetext { height: 2; width: 100%; content-align: center middle; }
    #ledbox { width: 2fr; border: round $accent; padding: 0 1; }
    #ledbox Led { height: 1; }
    #middle { height: 18; }
    .panel { width: 1fr; border: round $primary; padding: 0 1; }
    #stats { width: 1.35fr; }
    #log { height: 1fr; border: round $primary; }
    """

    BINDINGS = [
        Binding("d", "query_data", "Daten abfragen"),
        Binding("t", "query_test", "Test abfragen"),
        Binding("p", "toggle_poll", "Auto-Abfrage"),
        Binding("m", "switch_mode", "Modus"),
        Binding("r", "reconnect", "Neu verbinden"),
        Binding("c", "clear", "Reset"),
        Binding("h", "toggle_hex", "Hex"),
        Binding("s", "sim_sync", "Sim: Sync", show=False),
        Binding("a", "sim_dst", "Sim: SZ/WZ-Ankünd.", show=False),
        Binding("l", "sim_leap", "Sim: Schaltsek.", show=False),
        Binding("x", "sim_corrupt", "Sim: Fehler", show=False),
        Binding("q", "quit", "Beenden"),
    ]

    def __init__(self, port: str | None, mode: Mode, checksum: str = "auto",
                 rtscts: bool = False, poll_interval: float = 5.0):
        """Create the app.

        `port=None` selects the built-in simulator.  `checksum` is the EWSD
        checksum mode, `rtscts` enables hardware flow control and
        `poll_interval` is the period of the automatic SIE:D? query.
        """
        super().__init__()
        self.port = port
        self.mode = mode
        self.checksum = checksum
        self.rtscts = rtscts
        self.poll_interval = poll_interval
        self.auto_poll = False
        self.show_hex = False
        self.link: ClockLink | None = None
        self.stats = Stats()
        self.last_time: Telegram | None = None
        self.last_time_mono = 0.0
        self.last_any: Telegram | None = None
        self.last_test: Telegram | None = None
        self.last_error = ""
        self.flash_rx = 0.0
        self.flash_err = 0.0
        self.last_poll = 0.0

    # ------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        """Build the widget tree."""
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="clockbox"):
                yield Digits("--:--:--", id="time")
                with Horizontal(id="daterow"):
                    yield Static("--", id="weekday")
                    yield Digits("--.--.--", id="date")
                yield Static("", id="datetext")
            with Vertical(id="ledbox"):
                yield Led("Sommerzeit", "yellow", id="led_summer")
                yield Led("Winterzeit", "yellow", id="led_winter")
                yield Led("Antennensignal", "green", id="led_antenna")
                yield Led("Feldstärke", "green", id="led_field")
                yield Led("System EWSD", "red", id="led_ewsd")
                yield Led("System S12", "red", id="led_s12")
                yield Static("─" * 30, classes="sep")
                yield Led("Telegramm", "cyan", id="led_rx")
                yield Led("Fehler", "red", id="led_err")
                yield Led("Verbindung", "green", id="led_conn")
        with Horizontal(id="middle"):
            yield Static(id="status", classes="panel")
            yield Static(id="fields", classes="panel")
            yield Static(id="stats", classes="panel")
        yield RichLog(id="log", max_lines=1000, wrap=False, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        """Set panel titles, open the connection and start the timers."""
        self.query_one("#status").border_title = "Status"
        self.query_one("#fields").border_title = "Telegramm"
        self.query_one("#stats").border_title = "Statistik"
        self.query_one("#log").border_title = "Protokoll"
        self.query_one("#clockbox").border_title = "Uhrzeit / Datum"
        self.query_one("#ledbox").border_title = "Anzeigen"
        self.connect()
        self.set_interval(0.02, self.pump)
        self.set_interval(0.1, self.tick)
        self.refresh_panels()

    # ------------------------------------------------------------------
    @property
    def simulated(self) -> bool:
        """True when running against the built-in simulator."""
        return self.port is None

    def connect(self) -> None:
        """(Re)open the transport for the current mode and port."""
        if self.link:
            self.link.stop()
        if self.simulated:
            transport = SimTransport(self.mode, self.checksum)
        else:
            transport = SerialTransport(self.port, self.mode, self.rtscts)
        self.link = ClockLink(transport, self.mode, self.checksum)
        self.link.start()
        self.sub_title = f"{self.mode.label} · {transport.name}"
        self.log_line("INFO", Text(f"Verbinde {transport.name}, Modus {self.mode.label}"), "cyan")
        if self.simulated:
            self.log_line("INFO", Text("Simulator: s=Sync-Zustand  a=SZ/WZ-Ankündigung  "
                                       "l=Schaltsekunde  x=fehlerhaftes Telegramm"), "cyan")

    def on_unmount(self) -> None:
        """Close the connection when the app exits."""
        if self.link:
            self.link.stop()

    # ------------------------------------------------------------------
    def pump(self) -> None:
        """Drain the link's event queue and update counters, log and panels."""
        if not self.link:
            return
        changed = False
        while True:
            try:
                ev = self.link.events.get_nowait()
            except queue.Empty:
                break
            changed = True
            if isinstance(ev, RawEvent):
                self.stats.rx_bytes += len(ev.data)
            elif isinstance(ev, TxEvent):
                self.stats.tx_bytes += len(ev.data)
                self.log_line("TX", self.fmt_bytes(ev.data), "magenta", ev.ts)
            elif isinstance(ev, ErrorEvent):
                self.last_error = ev.message
                self.flash_err = time.monotonic()
                self.log_line("ERR", Text(ev.message), "red", ev.ts)
            elif isinstance(ev, RxEvent):
                self.handle_rx(ev.item)
        if changed:
            self.refresh_panels()

    def handle_rx(self, item: Telegram | Junk) -> None:
        """Account for one decoded telegram or junk run.

        Only fully valid time telegrams update the displayed clock; periodic
        telegrams additionally feed the interval and offset statistics.
        """
        s = self.stats
        if isinstance(item, Junk):
            s.junk_bytes += len(item.raw)
            self.flash_err = time.monotonic()
            self.log_line("RX?", self.fmt_bytes(item.raw) + Text(f"  [{item.reason}]", "red"),
                          "red", item.rx_time)
            return
        s.telegrams += 1
        self.flash_rx = time.monotonic()
        self.last_any = item
        note = Text("  ok", "green") if item.ok else Text("  " + "; ".join(item.errors), "red")
        self.log_line("RX", self.fmt_bytes(item.raw) + note, "green" if item.ok else "red",
                      item.rx_time)
        if "Rahmenfehler" in item.errors:
            s.frame_errors += 1
        if item.checksum_ok is False:
            s.checksum_errors += 1
        if item.kind is Kind.TEST:
            s.tests += 1
            self.last_test = item
            if item.ok:
                s.good += 1
            return
        if item.errors and item.checksum_ok is not False and "Rahmenfehler" not in item.errors:
            s.plausibility_errors += 1
        if not item.ok:
            self.flash_err = time.monotonic()
            return
        s.good += 1
        if item.is_answer:
            s.answers += 1
        else:
            s.periodic += 1
            if s.last_periodic_rx is not None:
                s.last_interval = item.rx_time - s.last_periodic_rx
                s.intervals.append(s.last_interval)
            s.last_periodic_rx = item.rx_time
        if item.clock_time:
            self.last_time = item
            self.last_time_mono = time.monotonic() - (time.time() - item.rx_time)
            # Answers leave the clock at an arbitrary point within the second,
            # so only periodic telegrams give a meaningful offset.
            off = None if item.is_answer else self.offset_ms(item)
            if off is not None:
                s.offsets.append(off)

    def offset_ms(self, t: Telegram) -> float | None:
        """Clock time minus host time when the telegram began on the wire."""
        if not t.clock_time or BERLIN is None:
            return None
        summer = t.status.summer if t.status else None
        aware = t.clock_time.replace(tzinfo=BERLIN, fold=0 if summer in (None, True) else 1)
        wire = 0.0 if self.simulated else frame_duration(t.mode, len(t.raw))
        return (aware.timestamp() - (t.rx_time - wire)) * 1000.0

    # ------------------------------------------------------------------
    def fmt_bytes(self, data: bytes) -> Text:
        """Readable form of `data`, optionally followed by a hex dump."""
        txt = Text(render_bytes(data))
        if self.show_hex:
            txt += Text(f"   [{hex_bytes(data)}]", "grey50")
        return txt

    def log_line(self, tag: str, body: Text, color: str, ts: float | None = None) -> None:
        """Append a time-stamped, colour-tagged line to the log."""
        ts = time.time() if ts is None else ts
        stamp = _dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        line = Text.assemble((f"{stamp} ", "grey50"), (f"{tag:<5}", f"bold {color}"), body)
        try:
            self.query_one("#log", RichLog).write(line)
        except Exception:
            pass

    # ------------------------------------------------------------------
    def current_clock(self) -> tuple[_dt.datetime | None, float]:
        """Extrapolated clock time and the age of the last valid telegram.

        Returns ``(None, inf)`` before the first valid telegram.
        """
        if not self.last_time or not self.last_time.clock_time:
            return None, float("inf")
        age = time.monotonic() - self.last_time_mono
        return self.last_time.clock_time + _dt.timedelta(seconds=age), age

    def tick(self) -> None:
        """Redraw clock, date and LEDs; trigger the automatic query when due."""
        now, age = self.current_clock()
        time_w = self.query_one("#time", Digits)
        time_w.set_class(STALE_WARN < age <= STALE_LOST, "stale")
        time_w.set_class(age > STALE_LOST and now is not None, "lost")
        if now:
            time_w.update(now.strftime("%H:%M:%S"))
            self.query_one("#date", Digits).update(now.strftime("%d.%m.%y"))
            self.query_one("#weekday", Static).update(WEEKDAYS_DE[now.weekday()] + ".")
            zone = self.last_time.status.zone if self.last_time.status else "?"
            sync = self.last_time.status.sync.value if self.last_time.status else ""
            state = ("" if age <= STALE_WARN else
                     f"  ·  [b]kein Telegramm seit {age:.0f} s – Anzeige extrapoliert[/b]")
            self.query_one("#datetext", Static).update(
                f"{WEEKDAYS_LONG[now.weekday()]}, {now.day}. {MONTHS_DE[now.month - 1]} "
                f"{now.year}  ·  {zone}  ·  {sync}{state}")
        else:
            self.query_one("#datetext", Static).update(
                "[b]warte auf erstes gültiges Zeittelegramm …[/b]")

        st = self.last_time.status if self.last_time else None
        fresh = age <= STALE_WARN
        q = self.query_one
        q("#led_summer", Led).set("on" if st and st.summer is True else "off")
        q("#led_winter", Led).set("on" if st and st.summer is False else "off")
        if not st or not fresh:
            q("#led_antenna", Led).set("off", "kein Telegramm" if not fresh else "")
        elif st.sync in (SyncState.RADIO_HIGH, SyncState.RADIO_NORMAL):
            q("#led_antenna", Led).set("on", "synchron")
        elif st.sync is SyncState.QUARTZ:
            q("#led_antenna", Led).set("blink", "asynchron")
        else:
            q("#led_antenna", Led).set("off", "ungültig")
        q("#led_field", Led).set("na", "nicht über RS232")
        q("#led_ewsd", Led).set("on" if self.mode is Mode.EWSD else "off")
        q("#led_s12", Led).set("on" if self.mode is Mode.S12 else "off")
        mono = time.monotonic()
        q("#led_rx", Led).set("on" if mono - self.flash_rx < 0.15 else "off")
        q("#led_err", Led).set("on" if mono - self.flash_err < 1.0 else "off",
                               self.last_error[:30] if mono - self.flash_err < 5 else "")
        conn = self.link is not None and self.link.connected
        q("#led_conn", Led).set("on" if conn else "off", "" if conn else "getrennt")
        for led in self.query(Led):
            if led.state == "blink":
                led.refresh()

        if (self.auto_poll and self.mode is Mode.EWSD and conn
                and mono - self.last_poll >= self.poll_interval):
            self.last_poll = mono
            self.action_query_data()

    # ------------------------------------------------------------------
    def refresh_panels(self) -> None:
        """Redraw the status, telegram and statistics panels."""
        self.query_one("#status", Static).update(self.render_status())
        self.query_one("#fields", Static).update(self.render_fields())
        self.query_one("#stats", Static).update(self.render_stats())

    def render_status(self):
        """Rich renderable for the status panel."""
        t = self.last_any if self.last_any and self.last_any.kind is Kind.TIME else self.last_time
        if not t or not t.status:
            return Text("noch kein Status empfangen", "grey50")
        st = t.status
        tbl = Table(box=None, expand=True, padding=(0, 1), show_edge=False)
        tbl.add_column("Bit", style="bold", no_wrap=True)
        tbl.add_column("Wert", no_wrap=True)
        tbl.add_column("Bedeutung")
        if st.raw is not None:
            bits = " ".join(f"{(st.raw >> i) & 1}" for i in range(7, -1, -1))
            tbl.add_row("raw", Text(f"{st.raw:02X}h", "bold cyan"), Text(f"7 6 5 4 3 2 1 0\n{bits}", "cyan"))
        for r in st.rows:
            style = "" if r.active else "grey50"
            if r.active and ("ungültig" in r.meaning or "Ankündigung einer" in r.meaning
                             or r.meaning.startswith("Ankündigungsstunde")):
                style = "bold yellow"
            tbl.add_row(r.bits, r.value, Text(r.meaning, style))
        sync_style = {SyncState.RADIO_HIGH: "bold green", SyncState.RADIO_NORMAL: "green",
                      SyncState.QUARTZ: "bold yellow", SyncState.INVALID: "bold red"}.get(st.sync, "")
        summary = Table.grid(padding=(0, 1))
        summary.add_column(style="grey62")
        summary.add_column()
        summary.add_row("Betrieb", Text(st.sync.value, sync_style))
        summary.add_row("Zeitzone", Text(st.zone, "bold"))
        flags = []
        if st.dst_announcement:
            flags.append("SZ/WZ-Umschaltung angekündigt")
        if st.leap_announcement:
            flags.append("Schaltsekunde angekündigt")
        if st.dst_switch:
            flags.append("Umschaltung erfolgt")
        summary.add_row("Hinweise", Text(", ".join(flags) or "keine", "yellow" if flags else "grey50"))
        out = Table.grid(expand=True)
        out.add_row(summary)
        out.add_row("")
        out.add_row(tbl)
        return out

    def render_fields(self):
        """Rich renderable for the telegram panel."""
        t = self.last_any
        if not t:
            return Text("noch kein Telegramm empfangen", "grey50")
        tbl = Table(box=None, expand=True, padding=(0, 1), show_edge=False)
        tbl.add_column("Feld", style="bold", no_wrap=True)
        tbl.add_column("Roh", no_wrap=True, style="cyan")
        tbl.add_column("Wert")
        for name, raw, val in t.fields():
            style = "red" if ("FEHLER" in val or "passt nicht" in val or "erwartet" in val) else ""
            tbl.add_row(name, raw, Text(val, style))
        out = Table.grid(expand=True)
        age = time.time() - t.rx_time
        kind = {Kind.TIME: "Zeittelegramm", Kind.TEST: "Testantwort", Kind.QUERY: "Anfrage"}[t.kind]
        head = Text(f"{kind} · {len(t.raw)} Byte · vor {age:.1f} s", "grey62")
        out.add_row(head)
        if t.errors:
            out.add_row(Text("; ".join(t.errors), "bold red"))
        out.add_row(tbl)
        if self.last_test:
            lt = self.last_test
            out.add_row("")
            out.add_row(Text(f"Letzter Test ({_dt.datetime.fromtimestamp(lt.rx_time):%H:%M:%S}): "
                             f"{render_bytes(lt.test_data)}  [{hex_bytes(lt.test_data)}]",
                             "green" if lt.ok else "red"))
        return out

    def render_stats(self):
        """Rich renderable for the statistics panel."""
        s = self.stats
        g = Table.grid(padding=(0, 1), expand=True)
        g.add_column(style="grey62", no_wrap=True)
        g.add_column(justify="right", no_wrap=True)
        g.add_column(style="grey62", no_wrap=True)
        g.add_column(justify="right", no_wrap=True)
        settings = SERIAL_SETTINGS[self.mode]
        flen = EWSD_FRAME_LEN if self.mode is Mode.EWSD else S12_FRAME_LEN
        g.add_row("Schnittstelle", settings.describe(), "Rahmen", f"{flen} B / {frame_duration(self.mode, flen)*1000:.0f} ms")
        g.add_row("Telegramme", str(s.telegrams), "gültig", Text(str(s.good), "green"))
        g.add_row("sekündlich", str(s.periodic), "Antworten", str(s.answers))
        g.add_row("Testantworten", str(s.tests), "Anfragen D/T", f"{s.queries_data}/{s.queries_test}")
        err = lambda n: Text(str(n), "bold red" if n else "")
        g.add_row("Rahmenfehler", err(s.frame_errors), "Prüfsummenfehler", err(s.checksum_errors))
        g.add_row("Plausibilität", err(s.plausibility_errors), "Fremdbytes", err(s.junk_bytes))
        g.add_row("RX Bytes", str(s.rx_bytes), "TX Bytes", str(s.tx_bytes))
        if s.intervals:
            mean = statistics.fmean(s.intervals)
            jit = statistics.pstdev(s.intervals) * 1000 if len(s.intervals) > 1 else 0.0
            g.add_row("Intervall", f"{s.last_interval*1000:.0f} ms", "Mittel/σ", f"{mean*1000:.0f}/{jit:.1f} ms")
        else:
            g.add_row("Intervall", "–", "Mittel/σ", "–")
        if s.offsets:
            last = s.offsets[-1]
            mean = statistics.fmean(s.offsets)
            col = "green" if abs(last) < 500 else ("yellow" if abs(last) < 2000 else "red")
            g.add_row("Δ zum PC", Text(f"{last:+.0f} ms", col), "Mittel", f"{mean:+.0f} ms")
        else:
            g.add_row("Δ zum PC", "–", "Mittel", "–")
        _, age = self.current_clock()
        g.add_row("Alter Zeit", "–" if age == float("inf") else f"{age:.1f} s",
                  "Laufzeit", str(_dt.timedelta(seconds=int(time.time() - s.started))))
        cs = self.link.decoder.checker if self.link else None
        cs_text = "–"
        if self.mode is Mode.EWSD and cs:
            cs_text = cs.locked.name if cs.locked else ("aus" if cs.mode == "none" else "suche …")
        g.add_row("Auto-Abfrage", f"{self.poll_interval:g} s" if self.auto_poll else "aus",
                  "Prüfsummenverf.", cs_text)
        if self.simulated and isinstance(self.link.transport, SimTransport):
            em = self.link.transport.emulator
            g.add_row("", "", "", "")
            g.add_row(Text("Simulator", "bold magenta"), Text(em.sync.value, "magenta"), "", "")
            g.add_row("Ankündigung", f"SZ/WZ {'ja' if em.dst_announcement else 'nein'}",
                      "Schaltsek.", "ja" if em.leap_announcement else "nein")
        return g

    # ------------------------------------------------------------------
    def action_query_data(self) -> None:
        """Key d: send the EWSD data query SIE:D?."""
        if self.mode is not Mode.EWSD:
            self.notify("Abfragen gibt es nur im EWSD-Modus", severity="warning")
            return
        self.stats.queries_data += 1
        self.link.send(QUERY_DATA)

    def action_query_test(self) -> None:
        """Key t: send the EWSD test query SIE:T?."""
        if self.mode is not Mode.EWSD:
            self.notify("Abfragen gibt es nur im EWSD-Modus", severity="warning")
            return
        self.stats.queries_test += 1
        self.link.send(QUERY_TEST)

    def action_toggle_poll(self) -> None:
        """Key p: switch the periodic SIE:D? query on or off."""
        self.auto_poll = not self.auto_poll
        self.last_poll = 0.0
        self.notify(f"Auto-Abfrage {'ein' if self.auto_poll else 'aus'}")
        self.refresh_panels()

    def action_switch_mode(self) -> None:
        """Key m: toggle EWSD/S12, reset all state and reconnect."""
        self.mode = Mode.S12 if self.mode is Mode.EWSD else Mode.EWSD
        self.reset_state()
        self.connect()
        self.refresh_panels()

    def action_reconnect(self) -> None:
        """Key r: close and reopen the transport."""
        self.connect()

    def reset_state(self) -> None:
        """Forget all received telegrams and counters."""
        self.stats = Stats()
        self.last_time = self.last_any = self.last_test = None
        self.last_error = ""

    def action_clear(self) -> None:
        """Key c: reset state and clear the log."""
        self.reset_state()
        self.query_one("#log", RichLog).clear()
        self.refresh_panels()

    def action_toggle_hex(self) -> None:
        """Key h: show or hide hex dumps in the log."""
        self.show_hex = not self.show_hex

    def _emulator(self):
        """The simulator's emulator, or None (with a notice) on a real port."""
        if self.simulated and self.link and isinstance(self.link.transport, SimTransport):
            return self.link.transport.emulator
        self.notify("nur im Simulator verfügbar", severity="warning")
        return None

    def action_sim_sync(self) -> None:
        """Key s (simulator): cycle the synchronisation state."""
        if em := self._emulator():
            self.notify(f"Simulator: {em.cycle_sync().value}")
            self.refresh_panels()

    def action_sim_dst(self) -> None:
        """Key a (simulator): toggle the DST change announcement."""
        if em := self._emulator():
            em.dst_announcement = not em.dst_announcement
            self.refresh_panels()

    def action_sim_leap(self) -> None:
        """Key l (simulator): toggle the leap second announcement."""
        if em := self._emulator():
            em.leap_announcement = not em.leap_announcement
            self.refresh_panels()

    def action_sim_corrupt(self) -> None:
        """Key x (simulator): corrupt the next telegram."""
        if em := self._emulator():
            em.corrupt_next = True
