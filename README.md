# UA509T TGP – EWSD / S12 Werkzeug

Terminal-Monitor und Emulator für die Meinberg-Funkuhr **UA509T TGP** (DCF77) mit
ihren beiden fest parametrierten Schnittstellen-Betriebsarten:

| Modus | Schnittstelle | Telegramm |
|---|---|---|
| Siemens **EWSD** | 2400 Bd, 8N2 | `<SYN/ACK>DCxxssmmhhttmmjjw0yy<EOT>` (22 Byte), Abfragen `<ENQ>SIE:D?<EOT>` / `<ENQ>SIE:T?<EOT>` |
| Alcatel 1000 **S12** | 600 Bd, 8O1 | `<STX>xwhhmmssttmmjj<LF><CR><ETX>` (18 Byte) |

Ausführliche Dokumentation in [docs/](docs/README.md):
[Bedienung](docs/bedienung.md) · [Protokollreferenz](docs/protokoll.md) ·
[Architektur](docs/architektur.md) · [Entwicklung](docs/entwicklung.md)

## Installation

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Verwendung

```sh
# Monitor an der realen Uhr
.venv/bin/python -m ua509t monitor --port /dev/ttyUSB0 --mode ewsd
.venv/bin/python -m ua509t monitor --port COM3 --mode s12

# Ohne Hardware: eingebauter Simulator
.venv/bin/python -m ua509t monitor --simulate --mode ewsd

# Die Uhr auf einer seriellen Schnittstelle nachbilden (zum Testen eines Empfängers)
.venv/bin/python -m ua509t emulate --port /dev/ttyUSB1 --mode ewsd -v

# Verfügbare Schnittstellen
.venv/bin/python -m ua509t ports
```

Weitere Optionen: `--checksum` (EWSD-Prüfsummenverfahren), `--rtscts`
(Hardware-Handshake), `--poll` (Intervall der Auto-Abfrage in Sekunden).

## Bedienung

| Taste | Funktion |
|---|---|
| `d` | EWSD: Uhrendaten abfragen (`SIE:D?`) |
| `t` | EWSD: Testdaten abfragen (`SIE:T?`) |
| `p` | EWSD: zyklische Auto-Abfrage ein/aus |
| `m` | Modus EWSD ⇄ S12 umschalten (Schnittstelle wird neu parametriert) |
| `r` | Schnittstelle neu öffnen |
| `c` | Statistik und Protokoll zurücksetzen |
| `h` | Hex-Darstellung im Protokoll ein/aus |
| `s` `a` `l` `x` | Simulator: Sync-Zustand, SZ/WZ-Ankündigung, Schaltsekunden-Ankündigung, fehlerhaftes Telegramm |
| `q` | Beenden |

## Anzeige

* **Uhrzeit / Datum** – große Digitalanzeige im Stil der Frontplatte, 10-mal pro
  Sekunde aktualisiert. Zwischen zwei Telegrammen wird ab dem letzten gültigen
  Telegramm weitergezählt; fehlen Telegramme, färbt sich die Anzeige gelb
  (> 2,5 s) bzw. rot (> 10 s).
* **Anzeigen** – Nachbildung der Front-LEDs (Sommerzeit, Winterzeit,
  Antennensignal ein/blinkend/aus, System EWSD/S12) sowie Telegramm-, Fehler- und
  Verbindungsanzeige. Die Feldstärke wird über RS232 nicht übertragen.
* **Status** – Statusbyte roh, als Bitmuster und Bit für Bit nach der Tabelle des
  Handbuchs dekodiert, mit Zusammenfassung (Betriebsart, Zeitzone, Ankündigungen).
* **Telegramm** – alle Felder des zuletzt empfangenen Telegramms (roh und
  interpretiert), Plausibilitätsfehler, letzte Testantwort.
* **Statistik** – Zähler für Telegramme, Antworten, Rahmen-, Prüfsummen- und
  Plausibilitätsfehler, Fremdbytes, Telegrammintervall mit Jitter und
  Abweichung zur PC-Uhr (korrigiert um die Übertragungsdauer des Rahmens).
* **Protokoll** – alle gesendeten und empfangenen Daten mit Zeitstempel,
  Steuerzeichen als `<STX>`, `<EOT>` usw.

## Anmerkungen zum Protokoll

* **Rahmenerkennung über die Länge.** Das S12-Statuszeichen ist ein rohes Byte
  und kann z. B. den Wert `STX` oder `ETX` annehmen. Telegramme werden daher am
  Startzeichen erkannt und über die feste Länge und die Endzeichen geprüft.
* **EWSD-Prüfsumme.** Das Handbuch nennt das Feld `yy` nur „Prüfsumme“, ohne das
  Verfahren festzulegen. Im Modus `--checksum auto` werden XOR, Summe mod 256
  und Zweierkomplement (jeweils mit und ohne Startzeichen) geprüft. Das erste
  passende Verfahren wird übernommen und in der Statistik angezeigt. Ein
  bestimmtes Verfahren lässt sich mit z. B. `--checksum xor` festlegen;
  `--checksum none` schaltet die Prüfung ab.
* **S12-Statusbits** werden wörtlich nach der Tabelle im Handbuch dekodiert
  (Bits 7–6 als vierwertiges Feld, Bit 5 ungültig, Bit 4 Genauigkeit). Die
  Bits 3–0 sind nicht definiert und werden nur roh angezeigt.
* **EWSD-Status `xx`** wird als zweistellige Hexadezimalzahl interpretiert.
* Das Jahr `jj` wird als 20jj gewertet, eine Schaltsekunde (`ss = 60`) wird erkannt.

## Tests

```sh
.venv/bin/python -m pytest
```
