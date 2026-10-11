# Entwicklung

## Umgebung

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
```

## Tests

```sh
.venv/bin/python -m pytest -v
```

`tests/test_protocol.py` deckt die Protokollschicht und den Emulator ab:

| Test | prüft |
|---|---|
| `test_s12_roundtrip`, `test_ewsd_roundtrip_and_layout` | Byte-Layout der Telegramme und vollständige Dekodierung |
| `test_ewsd_answer_start_char` | ACK-Antwort wird als Antwort erkannt |
| `test_ewsd_status_bits`, `test_s12_status_bits` | Statusbits |
| `test_checksum_autodetect` | jedes Prüfsummenverfahren wird erkannt |
| `test_checksum_error_detected` | verfälschtes Telegramm fällt auf |
| `test_weekday_mismatch_and_leap_second` | Plausibilität, Schaltsekunde 23:59:60 |
| `test_s12_status_colliding_with_control_chars` | Statusbyte = STX/ETX bricht die Rahmenerkennung nicht |
| `test_resync_after_garbage_and_split_feed` | Fremdbytes, falsches Startzeichen, Telegramm in zwei Teilen |
| `test_partial_frame_timeout` | Teilrahmen wird nach Pause verworfen |
| `test_ewsd_test_reply_vs_answer` | 10-Byte-Testantwort und 22-Byte-Antwort direkt hintereinander |
| `test_emulator_corruption_is_detected` | Taste `x` des Simulators erzeugt in beiden Betriebsarten einen erkennbaren Fehler |
| `test_emulator_answers_queries`, `test_emulator_periodic_s12` | Emulator: Anfragen, Sekundentakt, Ausrichtung auf die Sekundenmarke |

### Oberfläche ohne Terminal testen

Textual kann die Oberfläche ohne Bildschirm betreiben und Tastendrücke
einspielen:

```python
import asyncio
from ua509t.tui import UA509TApp
from ua509t.protocol import Mode

async def main():
    app = UA509TApp(None, Mode.EWSD)          # None = Simulator
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(2.5)
        await pilot.press("d", "t", "x")
        await pilot.pause(1.5)
        app.save_screenshot("ewsd.svg")
        print(app.stats)

asyncio.run(main())
```

### Gegen echte Hardware testen

1. Zuerst den Monitor mit `--checksum auto` starten und prüfen, welches
   Prüfsummenverfahren erkannt wird. Bleibt es bei „suche …“, das Rohprotokoll
   mit `h` sichern und in [protokoll.md](protokoll.md#8-offene-punkte-im-handbuch)
   nachtragen.
2. Statusbytes in allen Zuständen notieren: synchron, nach Abziehen der
   Antenne (Quarz), direkt nach dem Einschalten. Die S12-Auslegung in
   `decode_s12_status` bei Bedarf anpassen.
3. `SIE:T?` senden und die Testdaten notieren.

## Konventionen

* Code, Bezeichner, Kommentare und Docstrings auf Englisch. Texte der
  Oberfläche und der Dokumentation auf Deutsch, in der Fachsprache des
  Handbuchs (z. B. „Ankündigungsstunde“, „Quarzbetrieb“).
* `protocol.py` bleibt frei von Ein-/Ausgabe und Abhängigkeiten außerhalb der
  Standardbibliothek.
* Jede Funktion und Klasse hat einen Docstring.
* Feldpositionen im Code entsprechen den Tabellen in
  [protokoll.md](protokoll.md) (0-basiert).

## Zuordnung zum Handbuch

| Handbuch | Seite | Umsetzung |
|---|---|---|
| Inbetriebnahme, Synchronisation | 6–7 | [bedienung.md](bedienung.md#24-inbetriebnahme-der-uhr) |
| Kontroll-LEDs | 10 | `UA509TApp.tick`, [bedienung.md](bedienung.md#42-anzeigen-leds) |
| Signale an der Steckerleiste, MODE-Pin | 13–14 | [protokoll.md](protokoll.md#1-überblick) |
| Rückwandanschlüsse, SUB-D-Belegung | 15–17 | [bedienung.md](bedienung.md#2-anschluss-an-die-uhr) |
| Alcatel 1000 S12-Zeittelegramm | 18 | `parse_s12`, `decode_s12_status`, `build_s12` |
| EWSD-Zeittelegramm | 19–20 | `parse_ewsd`, `decode_ewsd_status`, `build_ewsd`, `ChecksumChecker` |
| Abfrage der Uhr (`SIE:D?`) | 20 | `QUERY_DATA`, `UA509TApp.action_query_data`, `ClockEmulator.receive` |
| Abfrage Testdaten (`SIE:T?`) | 20–21 | `QUERY_TEST`, `parse_ewsd_test`, `build_ewsd_test` |
| Freilauf, Genauigkeit | 12 | [protokoll.md](protokoll.md#7-zeitverhalten) |

## Version

Die Versionsnummer steht in `ua509t/__init__.py` (`__version__`).
