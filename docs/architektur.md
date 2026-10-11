# Architektur

## Module

```
ua509t/
├── __init__.py     Paketbeschreibung, Versionsnummer
├── __main__.py     Kommandozeile: monitor, emulate, ports
├── protocol.py     Protokoll: Konstanten, Statusbytes, Prüfsummen, Parser,
│                   Telegrammerzeugung, StreamDecoder (keine Ein-/Ausgabe)
├── emulator.py     ClockEmulator: erzeugt den Datenstrom einer UA509T und
│                   beantwortet EWSD-Anfragen
├── link.py         Transporte (SerialTransport, SimTransport) und ClockLink
│                   mit Empfangsthread und Ereigniswarteschlange
└── tui.py          Textual-Oberfläche UA509TApp
tests/
└── test_protocol.py
```

Die Abhängigkeiten gehen nur in eine Richtung:

```
__main__ ──▶ tui ──▶ link ──▶ emulator ──▶ protocol
                 └──────────────────────────▲
```

`protocol.py` hat keine Abhängigkeiten außerhalb der Standardbibliothek und
macht keine Ein-/Ausgabe. Dadurch lässt es sich ohne Schnittstelle vollständig
testen und in andere Programme einbinden (z. B. ein Logger oder ein
NTP-Referenztreiber).

## Datenfluss beim Empfang

```
 serielle Schnittstelle / Simulator
        │ read() alle ≤ 20 ms
        ▼
 ClockLink._run  (Hintergrundthread)
        │ RawEvent(bytes)                       → Byte-Zähler
        │ StreamDecoder.feed(bytes, Zeitstempel)
        │   ├─ Telegram  → RxEvent
        │   └─ Junk      → RxEvent
        ▼
 queue.Queue  ◀── TxEvent / ErrorEvent aus ClockLink.send
        │
        ▼ UA509TApp.pump()  alle 20 ms im UI-Thread
 handle_rx → Statistik, letzte Telegramme, Protokollzeile
        │
        ▼ UA509TApp.tick()  alle 100 ms
 Uhr extrapolieren, LEDs, Auto-Abfrage
```

Gründe für diesen Aufbau:

* **Empfang im eigenen Thread:** Bei 600 bps dauert ein S12-Telegramm 330 ms.
  Ein Empfangsthread, der nur liest und dekodiert, verliert auch dann keine
  Bytes, wenn das Neuzeichnen der Oberfläche einmal länger dauert.
* **Zeitstempel im Thread:** Der Zeitstempel wird direkt nach `read()`
  genommen, nicht erst beim Abholen aus der Warteschlange. Das hält die
  Messung von Intervall und „Δ zum PC“ frei vom Takt der Oberfläche.
* **Warteschlange statt Rückrufen:** Die Oberfläche wird nur aus ihrem eigenen
  Thread verändert. Dafür ist keine Synchronisation mit Textual nötig.
* **Sperre um read/write:** `ClockLink` schützt den Transport mit einem Lock,
  damit Abfragen aus dem UI-Thread nicht mit dem Lesen kollidieren. Lesen hat
  ein Timeout von 20 ms, so wartet `send` höchstens so lange.

## Protokollschicht

### Datentypen

| Typ | Zweck |
|---|---|
| `Mode` | Betriebsart EWSD/S12 |
| `SerialSettings`, `SERIAL_SETTINGS` | feste Leitungsparameter je Betriebsart |
| `SyncState` | dekodierte Betriebsart der Uhr (Funk hochgenau/normal, Quarz, ungültig) |
| `StatusBit`, `StatusInfo` | Statusbyte bitweise (Zeilen für die Anzeige) und zusammengefasst |
| `ChecksumAlgo`, `CHECKSUM_ALGOS`, `ChecksumChecker` | EWSD-Prüfsummenverfahren und automatische Erkennung |
| `Kind` | Zeittelegramm, Testantwort, Anfrage |
| `Telegram` | ein dekodierter Rahmen mit allen Feldern, abgeleiteten Werten und Fehlerliste |
| `Junk` | nicht zuordenbare Bytes mit Grund |
| `StreamDecoder` | zerlegt einen Bytestrom in `Telegram`/`Junk` |

### Funktionen

| Funktion | Zweck |
|---|---|
| `parse_s12`, `parse_ewsd`, `parse_ewsd_test`, `parse_ewsd_query` | einen vollständigen Rahmen dekodieren |
| `decode_s12_status`, `decode_ewsd_status` | Statusbyte dekodieren |
| `build_s12`, `build_ewsd`, `build_ewsd_test` | Rahmen erzeugen (Emulator, Tests) |
| `build_s12_status`, `build_ewsd_status` | Statusbyte erzeugen (Umkehrung der Decoder) |
| `render_bytes`, `hex_bytes` | Darstellung für Protokoll und Anzeige |
| `frame_duration` | Dauer eines Rahmens auf der Leitung |

`Telegram.errors` sammelt alle gefundenen Fehler als Klartext.
`Telegram.ok` ist wahr, wenn die Liste leer ist und die Prüfsumme nicht
ausdrücklich falsch ist. `Telegram.clock_time` wird nur gesetzt, wenn alle
Plausibilitätsprüfungen bestanden sind. Die Oberfläche übernimmt nur solche
Telegramme in die Uhranzeige.

### Zustand des StreamDecoder

```
          Byte ist kein Startzeichen
         ┌──────────────────────────┐
         ▼                          │
   ┌──────────┐  Startzeichen  ┌────┴──────────┐  Länge erreicht,  ┌─────────┐
   │  suchen  │───────────────▶│ sammeln (fest │──Ende korrekt────▶│ Telegram│
   └──────────┘                │  18/22/10/8 B)│                   └─────────┘
         ▲                     └────┬──────────┘
         │   Ende falsch: 1. Byte → Junk, ab Byte 2 neu suchen
         ├──────────────────────────┘
         │   > 0,3 s Pause mit Teilrahmen: alles → Junk
         └──────────────────────────
```

Weil die Länge fest ist, darf das Statusbyte beliebige Werte haben,
auch Steuerzeichen.

## Emulator

`ClockEmulator` ist rein passiv. `poll(ts)` liefert, was die Uhr seit dem
letzten Aufruf gesendet hätte, und `receive(data)` nimmt Bytes vom Host
entgegen. Dahinter steckt keine eigene Zeitsteuerung. Deshalb lässt sich
derselbe Code verwenden:

* im `SimTransport` (im Programm, vom Empfangsthread abgefragt),
* im Befehl `emulate` (Schleife über eine echte Schnittstelle),
* in den Tests mit fest vorgegebenen Zeitstempeln.

Zur Rahmenerkennung der Anfragen nutzt der Emulator den `StreamDecoder` mit
`clock_side=True`.

## Oberfläche

`UA509TApp` (Textual) besteht aus:

| Bereich | Widget | aktualisiert in |
|---|---|---|
| Uhrzeit, Datum | `Digits`, `Static` | `tick` (100 ms) |
| LEDs | eigene Klasse `Led` (`Static`) | `tick` |
| Status, Telegramm, Statistik | `Static` mit Rich-Tabellen | `refresh_panels`, nach jedem Ereignis |
| Protokoll | `RichLog` | `log_line` |

Die Uhranzeige wird extrapoliert. `last_time_mono` ist der Zeitpunkt der
monotonen Uhr, zu dem das letzte gültige Telegramm empfangen wurde,
zurückgerechnet auf den Zeitstempel des Empfangsthreads. Die angezeigte Zeit
ist `clock_time + (monotonic() − last_time_mono)`. Ein Verstellen der PC-Uhr
beeinflusst die Anzeige deshalb nicht.

## Erweiterungspunkte

* **Weiterer Transport** (z. B. TCP-Seriell-Umsetzer): Unterklasse von
  `Transport` mit `open/close/read/write`; `read` muss nach spätestens einigen
  10 ms zurückkehren. In `UA509TApp.connect` und `__main__` einhängen.
* **Weiteres Prüfsummenverfahren:** Eintrag in `CHECKSUM_ALGOS` in
  `protocol.py`; es erscheint dann automatisch in `--checksum` und in der
  Erkennung.
* **Andere Auswertung** (Logger, Datei-Export): `ClockLink` direkt verwenden
  und `events` auslesen; die Oberfläche wird dafür nicht gebraucht.
