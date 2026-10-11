# Bedienungsanleitung

Inhalt:

1. [Voraussetzungen und Installation](#1-voraussetzungen-und-installation)
2. [Anschluss an die Uhr](#2-anschluss-an-die-uhr)
3. [Befehle und Optionen](#3-befehle-und-optionen)
4. [Der Monitor](#4-der-monitor)
5. [Simulator](#5-simulator)
6. [Emulator auf einer realen Schnittstelle](#6-emulator-auf-einer-realen-schnittstelle)
7. [Fehlersuche](#7-fehlersuche)

---

## 1. Voraussetzungen und Installation

* Python 3.10 oder neuer (entwickelt mit 3.11)
* Ein Terminal mit mindestens 140 × 45 Zeichen und Farbunterstützung
  (macOS Terminal/iTerm2, Windows Terminal, gängige Linux-Terminals)
* Für den Betrieb an der Uhr: eine RS232-Schnittstelle oder ein
  USB-RS232-Adapter

```sh
cd UA509T_TGP_DTAG_tools
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip ...
```

Abhängigkeiten: `textual` (Oberfläche) und `pyserial` (Schnittstelle).
Für die Tests zusätzlich `pytest`.

## 2. Anschluss an die Uhr

### 2.1 Rückwand der UA509T TGP

| Anschluss | Steckverbinder | Kabel |
|---|---|---|
| COM0 | 9-pol. SUB-D | geschirmte Datenleitung |
| COM1 | 9-pol. SUB-D | geschirmte Datenleitung |
| Antenne | BNC | Koax, geschirmt (Lieferumfang: 5 m RG174) |
| Netz | Kaltgerätestecker | 230 V / 50 Hz |
| BOOT | Taster | nur für Firmware-Updates über COM0 |

COM0 und COM1 liefern dieselben Telegramme in derselben Betriebsart. Für den
Monitor reicht eine der beiden.

### 2.2 Belegung der SUB-D-Buchsen

Nach der Zeichnung im Handbuch (S. 17) entspricht die Belegung der üblichen
DTE-Belegung eines PCs:

| Pin | Signal | Richtung (aus Sicht der Uhr) |
|---|---|---|
| 2 | RxD | Eingang |
| 3 | TxD | Ausgang |
| 5 | GND | – |
| 7 | RTS | Ausgang |
| 8 | CTS | Eingang |

Weil Uhr und PC beide wie DTE belegt sind, braucht man ein
**Nullmodemkabel** (2↔3, 7↔8, 5↔5). Ein 1:1-Kabel funktioniert nicht.
Die Pinbelegung ist aus der Zeichnung abgelesen. Vor dem ersten Einsatz bitte
mit einem Messgerät prüfen, auf welchem Pin im Ruhezustand die negative
RS232-Spannung liegt: Das ist TxD.

Für den reinen Empfang der sekündlichen Telegramme reichen TxD (Uhr) → RxD (PC)
und GND. Für die EWSD-Abfragen wird zusätzlich RxD (Uhr) ← TxD (PC) benötigt.

### 2.3 Handshake

Die Uhr hat CTS als Eingang („Sendebereitschaft“). Ohne die Option `--rtscts`
setzt das Werkzeug RTS und DTR dauerhaft. Über ein Nullmodemkabel mit 7↔8
sieht die Uhr damit ein aktives CTS. Mit `--rtscts` übernimmt der
Schnittstellentreiber den Hardware-Handshake.

### 2.4 Inbetriebnahme der Uhr

1. Antenne anschließen und quer zur Richtung Frankfurt ausrichten. Abstand
   halten: etwa 1 m zu Rechnern, 20 cm zu Metall, mehrere Meter zu Monitoren.
2. Netz einschalten. In den ersten 2 Sekunden zeigt das Display die
   Firmware-Version (z. B. `V. 1.05.`), danach bis zur Synchronisation alle
   Segmente.
3. Spätestens nach drei Minuten ist die Uhr synchron: Die LED Antennensignal
   leuchtet dauerhaft, Uhrzeit und Datum stehen im Display. Erst dann sendet
   die Uhr auf den seriellen Schnittstellen.
4. Ist sie nach 6 Minuten nicht synchron, blinkt das Display im 0,5-s-Takt
   (Empfangsproblem).

## 3. Befehle und Optionen

Aufruf: `python -m ua509t <befehl> [optionen]`

### 3.1 `monitor` – Oberfläche starten

| Option | Standard | Bedeutung |
|---|---|---|
| `--port`, `-p` | – | Schnittstelle, z. B. `/dev/ttyUSB0`, `/dev/tty.usbserial-1410`, `COM3` |
| `--simulate` | aus | eingebauten Simulator statt Schnittstelle verwenden |
| `--mode`, `-m` | `ewsd` | `ewsd` oder `s12`; muss zur Einstellung der Uhr passen |
| `--checksum` | `auto` | EWSD-Prüfsummenverfahren: `auto`, `none`, `xor`, `sum`, `neg`, `xor-start`, `sum-start`, `neg-start` |
| `--rtscts` | aus | Hardware-Handshake RTS/CTS |
| `--poll` | `5` | Intervall der Auto-Abfrage (Taste `p`) in Sekunden |

`--port` oder `--simulate` muss angegeben werden.

### 3.2 `emulate` – Uhr nachbilden

| Option | Standard | Bedeutung |
|---|---|---|
| `--port`, `-p` | – | Schnittstelle (Pflicht) |
| `--mode`, `-m` | `ewsd` | Betriebsart |
| `--checksum` | `xor` | Prüfsummenverfahren der erzeugten EWSD-Telegramme |
| `--test-data` | `000000` | Inhalt der Antwort auf `SIE:T?` |
| `--no-periodic` | aus | keine sekündlichen Telegramme, nur Antworten auf Anfragen |
| `--verbose`, `-v` | aus | auch gesendete Daten ausgeben |

### 3.3 `ports` – Schnittstellen auflisten

Listet alle Schnittstellen, die das Betriebssystem kennt, mit Beschreibung.

### 3.4 Beispiele

```sh
python -m ua509t ports
python -m ua509t monitor -p /dev/ttyUSB0 -m ewsd
python -m ua509t monitor -p COM3 -m s12
python -m ua509t monitor -p /dev/ttyUSB0 -m ewsd --checksum xor --poll 2
python -m ua509t monitor --simulate -m s12
python -m ua509t emulate -p /dev/ttyUSB1 -m ewsd -v
```

## 4. Der Monitor

```
┌ Uhrzeit / Datum ───────────────────────────┐┌ Anzeigen ────────────────┐
│   14:30:05            (große Ziffern)      ││ ● Sommerzeit             │
│ Mo. 12.10.26                               ││ ● Winterzeit             │
│ Montag, 12. Oktober 2026 · MESZ · Funk…    ││ ● Antennensignal synchron│
└────────────────────────────────────────────┘│ ○ Feldstärke             │
                                              │ ● System EWSD / S12      │
                                              │ ● Telegramm ● Fehler     │
                                              │ ● Verbindung             │
                                              └──────────────────────────┘
┌ Status ──────────┐┌ Telegramm ───────────┐┌ Statistik ─────────────────┐
│ Betriebsart, Bits ││ Felder roh/gedeutet  ││ Zähler, Intervall, Δ zum PC│
└──────────────────┘└──────────────────────┘└────────────────────────────┘
┌ Protokoll ──────────────────────────────────────────────────────────────┐
│ 14:30:05.012 RX   <SYN>DCE00530141210261076<EOT> ok                     │
└─────────────────────────────────────────────────────────────────────────┘
```

### 4.1 Uhrzeit / Datum

* Große Ziffern: Uhrzeit HH:MM:SS und Datum TT.MM.JJ mit Wochentagskürzel,
  wie auf der Frontplatte der Uhr.
* Darunter: ausgeschriebenes Datum, Zeitzone (MEZ/MESZ) und Betriebsart.
* Die Anzeige wird 10-mal pro Sekunde aktualisiert. Zwischen zwei
  Telegrammen wird vom letzten **gültigen** Telegramm aus weitergezählt.
* Farbe: grün = aktuell; gelb = seit mehr als 2,5 s kein gültiges
  Zeittelegramm; rot = seit mehr als 10 s. Ab gelb erscheint zusätzlich
  der Hinweis „kein Telegramm seit n s – Anzeige extrapoliert“.

### 4.2 Anzeigen (LEDs)

| LED | Bedeutung |
|---|---|
| Sommerzeit | Statusbyte meldet MESZ |
| Winterzeit | Statusbyte meldet MEZ |
| Antennensignal | ein = Funkbetrieb (synchron); blinkt = Quarzbetrieb (asynchron); aus = ungültig oder keine Telegramme |
| Feldstärke | wird über RS232 nicht übertragen, daher immer „nicht über RS232“ |
| System EWSD / S12 | aktive Betriebsart des Werkzeugs |
| Telegramm | blitzt bei jedem empfangenen Telegramm |
| Fehler | leuchtet 1 s nach jedem Fehler; der Fehlertext bleibt 5 s stehen |
| Verbindung | Schnittstelle geöffnet |

Die ersten sechs LEDs bilden die Frontplatte nach. Sie werden aus dem
Statusbyte abgeleitet und können daher von der echten Front abweichen.
Die echte LED „Antennensignal“ zeigt z. B. das DCF77-Signal selbst an.

### 4.3 Status

* **Betrieb, Zeitzone, Hinweise:** Zusammenfassung des Statusbytes.
  Ankündigungen (Sommer-/Winterzeit-Umschaltung, Schaltsekunde) erscheinen
  gelb.
* **raw:** Statusbyte als Hex und als Bitmuster mit Bitnummern.
* **Tabelle:** jede Bitgruppe mit Wert und Bedeutung nach Handbuch.
  Reservierte oder undefinierte Bits sind grau.

### 4.4 Telegramm

Zeigt das zuletzt empfangene Telegramm beliebiger Art: Art, Länge, Alter,
gefundene Fehler (rot) und jedes Feld mit Rohinhalt und Bedeutung. Darunter
steht die letzte Antwort auf `SIE:T?`.

### 4.5 Statistik

| Eintrag | Bedeutung |
|---|---|
| Schnittstelle / Rahmen | Leitungsparameter, Telegrammlänge und Dauer auf der Leitung |
| Telegramme / gültig | alle erkannten Rahmen / davon fehlerfrei |
| sekündlich / Antworten | `SYN`- bzw. S12-Telegramme / `ACK`-Zeittelegramme |
| Testantworten, Anfragen D/T | Antworten auf `SIE:T?`; gesendete `SIE:D?`/`SIE:T?` |
| Rahmenfehler | Rahmen mit falscher Länge oder falschen Begrenzern |
| Prüfsummenfehler | EWSD-Prüfsumme passt nicht zum erkannten Verfahren |
| Plausibilität | Ziffern, Wertebereiche, Datum, Wochentag oder Festwert falsch |
| Fremdbytes | Bytes, die keinem Telegramm zugeordnet werden konnten |
| RX/TX Bytes | Bytes empfangen / gesendet |
| Intervall, Mittel/σ | Abstand der letzten zwei sekündlichen Telegramme; Mittelwert und Standardabweichung über die letzten 60 |
| Δ zum PC, Mittel | Abweichung der Uhr zur PC-Uhr (siehe Protokollreferenz, Kapitel 7); grün < 0,5 s, gelb < 2 s, sonst rot |
| Alter Zeit | Sekunden seit dem letzten gültigen Zeittelegramm |
| Laufzeit | seit Start oder letztem Reset |
| Auto-Abfrage | Intervall oder „aus“ |
| Prüfsummenverf. | EWSD: erkanntes Verfahren, „suche …“ oder „aus“ |

Damit „Δ zum PC“ aussagekräftig ist, muss die PC-Uhr selbst synchron sein
(NTP).

### 4.6 Protokoll

Jede Zeile: Uhrzeit des PCs (ms), Richtung und Inhalt.

| Kennung | Bedeutung |
|---|---|
| `RX` | empfangenes Telegramm, danach „ok“ (grün) oder die Fehlerliste (rot) |
| `RX?` | Fremdbytes oder verworfenes unvollständiges Telegramm |
| `TX` | gesendete Anfrage |
| `ERR` | Schnittstellenfehler |
| `INFO` | Verbindungsaufbau und Hinweise |

Mit `h` wird zu jeder Zeile ein Hex-Dump eingeblendet. Das Protokoll behält
die letzten 1000 Zeilen.

### 4.7 Tasten

| Taste | Funktion |
|---|---|
| `d` | EWSD: `SIE:D?` senden |
| `t` | EWSD: `SIE:T?` senden |
| `p` | EWSD: `SIE:D?` zyklisch senden (Intervall `--poll`) ein/aus |
| `m` | Betriebsart wechseln. Die Schnittstelle wird mit den neuen Parametern neu geöffnet, alle Zähler werden zurückgesetzt. |
| `r` | Schnittstelle schließen und neu öffnen (z. B. nach Abziehen des USB-Adapters) |
| `c` | Statistik, Anzeigen und Protokoll zurücksetzen |
| `h` | Hex-Dump im Protokoll ein/aus |
| `s` `a` `l` `x` | nur im Simulator, siehe Kapitel 5 |
| `q` | Beenden |
| `Strg+P` | Befehlspalette von Textual |

## 5. Simulator

Mit `--simulate` läuft im Programm eine nachgebildete Uhr. Sie sendet zu jeder
vollen Sekunde ein Telegramm mit der Zeit der PC-Uhr (Europe/Berlin) und
beantwortet `SIE:D?` und `SIE:T?`.

| Taste | Wirkung |
|---|---|
| `s` | Sync-Zustand weiterschalten: Funk hochgenau → Funk normal → Quarz → ungültig |
| `a` | Ankündigung der Sommer-/Winterzeit-Umschaltung ein/aus |
| `l` | Ankündigung einer Schaltsekunde ein/aus (nur EWSD) |
| `x` | das nächste Telegramm verfälschen: Bei EWSD kippt ein Bit in einer Minutenziffer (Prüfsummenfehler), bei S12 ein Bit im Wochentag („Wochentag passt nicht“), weil S12 keine Prüfsumme hat. |

Der aktuelle Simulatorzustand steht unten in der Statistik.

## 6. Emulator auf einer realen Schnittstelle

`python -m ua509t emulate` macht den PC zur UA509T. Damit lässt sich die
Uhrenschnittstelle einer Vermittlungsstelle oder eines anderen Empfängers
testen, ohne dass eine echte Uhr nötig ist:

```sh
python -m ua509t emulate -p /dev/ttyUSB1 -m ewsd -v
```

Empfangene Anfragen werden mit `RX` ausgegeben, mit `-v` auch die gesendeten
Telegramme mit `TX`. Beenden mit Strg+C.

**Selbsttest ohne Uhr:** Zwei USB-Seriell-Adapter über ein Nullmodemkabel
verbinden, auf dem einen den Emulator, auf dem anderen den Monitor starten.
Unter Linux und macOS geht es auch ohne Hardware mit einem virtuellen
Schnittstellenpaar:

```sh
socat -d -d pty,raw,echo=0 pty,raw,echo=0     # gibt zwei /dev/pts/N bzw. /dev/ttysNNN aus
python -m ua509t emulate -p /dev/ttys004 -m ewsd
python -m ua509t monitor -p /dev/ttys005 -m ewsd
```

## 7. Fehlersuche

| Symptom | Mögliche Ursache |
|---|---|
| „Öffnen fehlgeschlagen“ | falscher Portname (`ports` aufrufen), Port von anderem Programm belegt, fehlende Rechte (Linux: Benutzer in Gruppe `dialout`) |
| keine Daten, Verbindung grün | Uhr noch nicht synchron (bis 3 min); 1:1- statt Nullmodemkabel; falscher COM-Ausgang; CTS der Uhr nicht aktiv (Kabel ohne 7↔8, ggf. `--rtscts` probieren) |
| nur Fremdbytes `RX?` | falsche Betriebsart (`m` drücken); Baudrate/Parität passt nicht zur Uhr |
| Prüfsummenverf. bleibt „suche …“ | die Uhr verwendet ein unbekanntes Verfahren; Telegramme werden trotzdem ausgewertet. Mit `--checksum none` die Prüfung abschalten und das Rohprotokoll (`h`) zur Analyse sichern. |
| ständig Prüfsummenfehler | mit `auto` wurde zufällig ein falsches Verfahren erkannt: Neustart oder Verfahren mit `--checksum` festlegen |
| Plausibilitätsfehler „Wochentag passt nicht“ | Störungen auf der Leitung; Kabel und Schirmung prüfen |
| Anzeige gelb/rot | Telegramme bleiben aus: Kabel, Uhr ausgeschaltet oder Uhr hat die Ausgabe eingestellt |
| Antennensignal blinkt | Uhr im Quarzbetrieb: Antenne und Empfang prüfen (siehe 2.4) |
| Δ zum PC groß | PC-Uhr nicht per NTP synchron, oder die Uhr läuft frei (Quarz) |
| Abfragen ohne Antwort | Leitung PC-TxD → Uhr-RxD fehlt; Uhr ist im S12-Modus (dort gibt es keine Abfragen) |
| Darstellung zerschnitten | Terminal vergrößern (mindestens 140 × 45) |
