# Protokollreferenz UA509T TGP

Diese Referenz beschreibt die seriellen Telegramme der Funkuhr UA509T TGP so,
wie sie im Werkzeug umgesetzt sind. Grundlage ist das Handbuch „Technische
Daten / Inbetriebnahme UA509T TGP“ (Meinberg, Stand 25. April 2002). Wo das
Handbuch unvollständig oder mehrdeutig ist, ist das ausdrücklich gekennzeichnet.

Inhalt:

1. [Überblick](#1-überblick)
2. [Steuerzeichen](#2-steuerzeichen)
3. [Betriebsart EWSD](#3-betriebsart-ewsd)
4. [Betriebsart Alcatel 1000 S12](#4-betriebsart-alcatel-1000-s12)
5. [Gemeinsame Feldregeln und Plausibilitätsprüfung](#5-gemeinsame-feldregeln-und-plausibilitätsprüfung)
6. [Rahmenerkennung im Datenstrom](#6-rahmenerkennung-im-datenstrom)
7. [Zeitverhalten](#7-zeitverhalten)
8. [Offene Punkte im Handbuch](#8-offene-punkte-im-handbuch)

---

## 1. Überblick

Die UA509T hat zwei unabhängige RS232-Schnittstellen (COM0, COM1). Beide
arbeiten fest in **einer** Betriebsart, die auf der Karte über den Pin MODE
(Steckerleiste 14a) gewählt wird:

| MODE-Pin | Betriebsart | Front-LED |
|---|---|---|
| offen | Siemens EWSD | „System EWSD“ |
| nach Masse | Alcatel 1000 S12 | „System S12“ |

| | EWSD | S12 |
|---|---|---|
| Baudrate | 2400 bps | 600 bps |
| Datenbits | 8 | 8 |
| Parität | keine | ungerade (odd) |
| Stoppbits | 2 | 1 |
| Bits pro Zeichen | 11 | 11 |
| Zeittelegramm | 22 Byte, sekündlich und auf Anfrage | 18 Byte, sekündlich |
| Anfragen | `SIE:D?`, `SIE:T?` | keine |

Die Schnittstellen sind erst nach der ersten DCF77-Synchronisation
funktionsbereit. Bei ungestörtem Empfang ist das spätestens drei Minuten nach
dem Einschalten der Fall.

Die übertragene Zeit ist die gesetzliche Zeit in Deutschland, also MEZ bzw.
MESZ, nicht UTC.

## 2. Steuerzeichen

| Name | Hex | Verwendung |
|---|---|---|
| STX | 02h | S12: Telegrammanfang |
| ETX | 03h | S12: Telegrammende |
| EOT | 04h | EWSD: Ende von Telegramm, Anfrage und Antwort |
| ENQ | 05h | EWSD: Anfang einer Anfrage |
| ACK | 06h | EWSD: Anfang einer Antwort (Zeit oder Test) |
| LF | 0Ah | S12: vor CR |
| CR | 0Dh | S12: vor ETX |
| SYN | 16h | EWSD: Anfang des sekündlichen Telegramms |

Im Protokollfenster des Werkzeugs werden Steuerzeichen als `<NAME>` und
nicht druckbare Bytes ohne Namen als `<xxh>` dargestellt.

---

## 3. Betriebsart EWSD

### 3.1 Zeittelegramm

Format: `<SYN|ACK>DCxxssmmhhttmmjjw0yy<EOT>`, 22 Byte.

| Pos. (0-basiert) | Länge | Feld | Inhalt |
|---|---|---|---|
| 0 | 1 | Start | `SYN` (16h) sekündlich, `ACK` (06h) als Antwort auf `SIE:D?` |
| 1–2 | 2 | Kennung | `DC` (DCF77) |
| 3–4 | 2 | `xx` | Status, zwei Hex-Ziffern (siehe 3.2) |
| 5–6 | 2 | `ss` | Sekunde 00–59, 60 bei Schaltsekunde |
| 7–8 | 2 | `mm` | Minute 00–59 |
| 9–10 | 2 | `hh` | Stunde 00–23 |
| 11–12 | 2 | `tt` | Tag 01–31 |
| 13–14 | 2 | `mm` | Monat 01–12 |
| 15–16 | 2 | `jj` | Jahr ohne Jahrhundert 00–99 |
| 17 | 1 | `w` | Wochentag 1–7, 1 = Montag |
| 18 | 1 | `0` | fester Wert, ASCII `0` |
| 19–20 | 2 | `yy` | Prüfsumme, zwei Hex-Ziffern (siehe 3.3) |
| 21 | 1 | Ende | `EOT` (04h) |

Die Zeit steht in umgekehrter Reihenfolge, also Sekunde–Minute–Stunde.

**Beispiel:** Montag, 12.10.2026, 14:30:05 MESZ, Funkbetrieb hochgenau
(Status E0h), Prüfsumme XOR:

```
<SYN>DCE00530141210261076<EOT>
16 44 43 45 30 30 35 33 30 31 34 31 32 31 30 32 36 31 30 37 36 04
```

Dieselbe Zeit als Antwort auf `SIE:D?` beginnt mit `06` (ACK) statt `16`.

### 3.2 Statusbyte `xx`

Das Statusbyte wird als zweistellige Hexadezimalzahl übertragen, zum Beispiel
`E0` für 11100000b.

| Bit | Wert | Bedeutung |
|---|---|---|
| 7–6 | 11 | Funkbetrieb mit hoher Genauigkeit |
| 7–6 | 10 | Funkbetrieb mit einfacher Genauigkeit |
| 7–6 | 01 | Quarzbetrieb (Freilauf) |
| 7–6 | 00 | Uhren-Daten ungültig |
| 5 | 1 / 0 | Sommerzeit (DT) / Winterzeit (ST) |
| 4 | 1 / 0 | Ankündigung einer Schaltsekunde / keine |
| 3 | 1 / 0 | Ankündigung einer DT-/ST-Umschaltung / keine |
| 2 | – | Reserve |
| 1 | – | im Handbuch nicht aufgeführt |
| 0 | 1 | DT-/ST-Umschaltung (durch DCF77) |

Typische Werte:

| Hex | Bedeutung |
|---|---|
| `E0` | Funk hochgenau, Sommerzeit |
| `C0` | Funk hochgenau, Winterzeit |
| `60` | Quarzbetrieb, Sommerzeit |
| `C8` | Funk hochgenau, Winterzeit, Umschaltung angekündigt |
| `00` | ungültig |

### 3.3 Prüfsumme `yy`

Das Handbuch nennt das Feld nur „Prüfsumme“ und legt das Verfahren **nicht**
fest. Das Werkzeug kennt daher sechs übliche Verfahren. Sie werden jeweils über
die Bytes von `D` bis einschließlich der festen `0` berechnet (Pos. 1–18), bzw.
bei den Varianten „-start“ zusätzlich über das Startzeichen (Pos. 0–18). Das
Ergebnis ist ein Byte, übertragen als zwei Hex-Ziffern in Großbuchstaben.

| Name | Verfahren | Ergebnis für das Beispiel |
|---|---|---|
| `xor` | XOR aller Bytes | `76` |
| `sum` | Summe mod 256 | `B6` |
| `neg` | Zweierkomplement der Summe | `4A` |
| `xor-start` | XOR inkl. Startzeichen | `60` |
| `sum-start` | Summe mod 256 inkl. Startzeichen | `CC` |
| `neg-start` | Zweierkomplement inkl. Startzeichen | `34` |

Wie das Werkzeug die Prüfsumme prüft (Option `--checksum`):

* `auto` (Standard): Alle Verfahren werden probiert. Das erste, das zur
  empfangenen Prüfsumme passt, wird für den Rest der Sitzung übernommen.
  Ab dann führt eine Abweichung zum Prüfsummenfehler. Solange kein Verfahren
  gepasst hat, gilt die Prüfsumme als „nicht geprüft“ und das Telegramm wird
  trotzdem ausgewertet.
* `xor`, `sum`, …: Das genannte Verfahren wird erzwungen.
* `none`: Die Prüfung ist abgeschaltet.

Der Emulator erzeugt standardmäßig `xor`.

### 3.4 Anfrage Uhrendaten

```
<ENQ>SIE:D?<EOT>
05 53 49 45 3A 44 3F 04
```

`SI` = Siemens, `E` = EWSD, `D` = Data. Die Uhr antwortet mit dem
Zeittelegramm aus 3.1, beginnend mit `ACK`.

### 3.5 Anfrage Testdaten

```
<ENQ>SIE:T?<EOT>
05 53 49 45 3A 54 3F 04
```

`T` = Test. Damit wird die Uhr zu einem Kurztest der Schnittstelle und der
Kabelverbindung aufgefordert. Antwort, 10 Byte:

```
<ACK>DCxxxxxx<EOT>
```

| Pos. | Länge | Inhalt |
|---|---|---|
| 0 | 1 | `ACK` |
| 1–2 | 2 | `DC` |
| 3–8 | 6 | Testdaten |
| 9 | 1 | `EOT` |

Was die sechs Testdaten-Zeichen bedeuten, sagt das Handbuch nicht. Das
Werkzeug zeigt sie roh und als Hex an. Der Emulator sendet `000000`
(einstellbar mit `--test-data`).

### 3.6 Ablauf

```
Uhr  ──<SYN>…<EOT>──────────────▶ Host      jede Sekunde
Host ──<ENQ>SIE:D?<EOT>─────────▶ Uhr
Uhr  ──<ACK>…(22 Byte)…<EOT>────▶ Host      Zeittelegramm als Antwort
Host ──<ENQ>SIE:T?<EOT>─────────▶ Uhr
Uhr  ──<ACK>DCxxxxxx<EOT>───────▶ Host      Testantwort
```

Antworten können zwischen zwei sekündlichen Telegrammen liegen. Weil eine
Antwort nur volle Sekunden enthält, aber zu einem beliebigen Zeitpunkt
innerhalb der Sekunde gesendet wird, nutzt das Werkzeug für die Abweichung zur
PC-Uhr nur die sekündlichen `SYN`-Telegramme.

---

## 4. Betriebsart Alcatel 1000 S12

### 4.1 Zeittelegramm

Format: `<STX>xwhhmmssttmmjj<LF><CR><ETX>`, 18 Byte.

| Pos. | Länge | Feld | Inhalt |
|---|---|---|---|
| 0 | 1 | Start | `STX` (02h) |
| 1 | 1 | `x` | Status, **ein rohes Byte** (siehe 4.2) |
| 2 | 1 | `w` | Wochentag 1–7, 1 = Montag |
| 3–4 | 2 | `hh` | Stunde 00–23 |
| 5–6 | 2 | `mm` | Minute 00–59 |
| 7–8 | 2 | `ss` | Sekunde 00–59, 60 bei Schaltsekunde |
| 9–10 | 2 | `tt` | Tag 01–31 |
| 11–12 | 2 | `mm` | Monat 01–12 |
| 13–14 | 2 | `jj` | Jahr 00–99 |
| 15 | 1 | | `LF` (0Ah) |
| 16 | 1 | | `CR` (0Dh) |
| 17 | 1 | Ende | `ETX` (03h) |

Die Reihenfolge ist LF vor CR, wie im Handbuch angegeben.

**Beispiel:** Montag, 12.10.2026, 14:30:05 MESZ, Status 00h:

```
<STX><NUL>1143005121026<LF><CR><ETX>
02 00 31 31 34 33 30 30 35 31 32 31 30 32 36 0A 0D 03
```

### 4.2 Statusbyte `x`

Die Tabelle des Handbuchs, wörtlich übernommen:

| 7 | 6 | 5 | 4 | Bedeutung |
|---|---|---|---|---|
| 1 | 1 | x | x | keine Ankündigungsstunde |
| 1 | 0 | x | x | Ankündigungsstunde (SZ-WZ-SZ) |
| 0 | 1 | x | x | Winterzeit (WZ) |
| 0 | 0 | x | x | Sommerzeit (SZ) |
| x | x | 1 | x | Uhrzeit/Datum ungültig |
| x | x | 0 | x | Quarzbetrieb |
| x | x | x | 1 | Funkbetrieb, normal |
| x | x | x | 0 | Funkbetrieb, hochgenau |

Bits 3–0 sind nicht definiert.

Die Tabelle ist mehrdeutig. Bits 7–6 mischen Ankündigung und Zeitzone, und
Bit 5 = 0 („Quarzbetrieb“) überschneidet sich mit Bit 4. Das Werkzeug legt sie
so aus:

| Feld | Auslegung |
|---|---|
| Bits 7–6 | vierwertiges Feld: 11 → keine Ankündigung (Zeitzone unbekannt), 10 → Ankündigungsstunde (Zeitzone unbekannt), 01 → MEZ, 00 → MESZ |
| Bit 5 | 1 → ungültig; 0 → gültig |
| Bit 4 | nur bei gültigen Daten: 1 → normale Genauigkeit, 0 → hohe Genauigkeit |

Der Emulator erzeugt: MESZ → 00, MEZ → 01, Ankündigungsstunde → 10;
synchron → Bit 5/4 = 0/0; Quarz oder normal → 0/1; ungültig → Bit 5 = 1.

**Wichtig:** Das Statusbyte kann jeden Wert annehmen, auch 00h, 02h (STX)
oder 03h (ETX). Ein Empfänger darf das Telegramm deshalb nicht am ersten
`ETX` beenden, sondern muss über die feste Länge arbeiten (siehe Kapitel 6).

---

## 5. Gemeinsame Feldregeln und Plausibilitätsprüfung

Für jedes Zeittelegramm prüft das Werkzeug:

1. **Rahmen:** Länge, Startzeichen, Kennung `DC` (EWSD), Endzeichen.
2. **Ziffern:** Alle Zeit- und Datumsfelder bestehen aus ASCII-Ziffern.
3. **Wertebereiche:** Stunde 0–23, Minute 0–59, Sekunde 0–60, Wochentag 1–7.
4. **Kalender:** Das Datum muss existieren (z. B. kein 30.02.).
5. **Wochentag:** `w` muss zum Datum passen.
6. **EWSD:** Festwert `0` an Pos. 18, Statusbyte als Hex lesbar, Prüfsumme.

Ein Telegramm, das eine dieser Prüfungen nicht besteht, wird protokolliert und
gezählt, aktualisiert aber die angezeigte Uhrzeit nicht.

Weitere Regeln:

* **Jahr:** `jj` wird als 2000 + jj ausgelegt.
* **Schaltsekunde:** `ss = 60` wird als gültig erkannt und markiert.
  Intern wird 23:59:60 als 00:00:00 des Folgetages geführt.
* **Zeitzone:** Die Zeit ist lokale Zeit (MEZ/MESZ). In der doppelt
  vorkommenden Stunde beim Wechsel von MESZ auf MEZ unterscheidet das
  Statusbit, welche Stunde gemeint ist.

## 6. Rahmenerkennung im Datenstrom

Der Empfänger (`StreamDecoder`) arbeitet so:

1. Bytes, die kein gültiges Startzeichen sind, werden übersprungen und als
   „Fremdbytes“ gemeldet.
2. Ab einem Startzeichen wird die feste Telegrammlänge abgewartet:
   * S12: `STX` + 17 Byte. Gültig, wenn Pos. 15–17 = `LF CR ETX`.
   * EWSD `SYN`: 22 Byte. Gültig, wenn Pos. 1–2 = `DC` und Pos. 21 = `EOT`.
   * EWSD `ACK`: Ist Pos. 9 ein `EOT`, ist es die 10-Byte-Testantwort,
     sonst ein 22-Byte-Zeittelegramm. Das ist eindeutig, weil Pos. 9 im
     Zeittelegramm immer eine Ziffer ist.
3. Passt das Ende nicht, gilt nur das erste Byte als Fremdbyte. Die Suche
   beginnt beim nächsten Byte neu, sodass ein eingestreutes Startzeichen
   nicht zum Verlust des folgenden Telegramms führt.
4. Ein unvollständiges Telegramm, nach dem 0,3 s lang nichts mehr kommt,
   wird verworfen ("unvollständiges Telegramm (Timeout)"). Innerhalb eines
   Telegramms liegen die Zeichen höchstens wenige Millisekunden auseinander,
   zwischen zwei Telegrammen dagegen fast eine Sekunde.

Im Emulator erkennt dieselbe Klasse mit `clock_side=True` die
8-Byte-Anfragen `<ENQ>SIE:?…<EOT>`.

## 7. Zeitverhalten

Dauer auf der Leitung (11 Bit pro Zeichen):

| Rahmen | EWSD (2400 bps) | S12 (600 bps) |
|---|---|---|
| Zeittelegramm | 22 Byte = 100,8 ms | 18 Byte = 330 ms |
| Anfrage | 8 Byte = 36,7 ms | – |
| Testantwort | 10 Byte = 45,8 ms | – |

Für die Abweichung zur PC-Uhr („Δ zum PC“) nimmt das Werkzeug an, dass das
erste Zeichen des sekündlichen Telegramms auf der Sekundenmarke gesendet wird.
Der Empfangszeitstempel markiert das Ende des Rahmens, deshalb wird die
Rahmendauer abgezogen:

```
Δ = Uhrzeit_im_Telegramm − (Empfangszeit − Rahmendauer)
```

Treiber- und USB-Latenzen (typisch 1–16 ms bei USB-Seriell-Adaptern) sind
nicht herausgerechnet. Der Wert ist eine Schätzung, keine Präzisionsmessung.

Freilauf der Uhr: Bei Empfangsstörung läuft die Uhr als Quarzuhr weiter.
Die Genauigkeit liegt laut Handbuch nach mehrstündigem Betrieb bei 10⁻⁶,
also etwa 86 ms pro Tag.

## 8. Offene Punkte im Handbuch

| Punkt | Umgang im Werkzeug |
|---|---|
| EWSD-Prüfsummenverfahren nicht angegeben | automatische Erkennung aus sechs Verfahren, erzwingbar per Option |
| EWSD-Statusbit 1 nicht aufgeführt | wird roh als „nicht definiert“ angezeigt |
| S12-Statustabelle mehrdeutig | wörtliche Dekodierung plus Auslegung nach 4.2, Rohbyte wird immer angezeigt |
| Bedeutung der EWSD-Testdaten `xxxxxx` | roh und als Hex angezeigt |
| Ob die S12-Ausgabe sekündlich erfolgt | wird angenommen; das Intervall wird in der Statistik gemessen |
| Jahrhundert | 20jj angenommen |

Sobald diese Punkte an einem realen Gerät geklärt sind, sollten diese Tabelle
und die betroffenen Funktionen in `ua509t/protocol.py` angepasst werden.
