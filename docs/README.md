# Dokumentation

| Dokument | Inhalt | für |
|---|---|---|
| [bedienung.md](bedienung.md) | Installation, Verkabelung, Befehle, alle Anzeigen und Tasten, Simulator, Emulator, Fehlersuche | Betrieb und Inbetriebnahme |
| [protokoll.md](protokoll.md) | EWSD- und S12-Telegramme Byte für Byte, Statusbits, Prüfsumme, Anfragen, Rahmenerkennung, Zeitverhalten, offene Punkte im Handbuch | Analyse und Integration |
| [architektur.md](architektur.md) | Module, Datenfluss, Threads, Decoder, Emulator, Oberfläche, Erweiterungspunkte | Weiterentwicklung |
| [entwicklung.md](entwicklung.md) | Tests, Test gegen Hardware, Konventionen, Zuordnung zum Handbuch | Weiterentwicklung |

Grundlage ist das Meinberg-Handbuch „Technische Daten / Inbetriebnahme UA509T TGP“
vom 25. April 2002.

Die API-Dokumentation steht als Docstrings im Code:

```sh
.venv/bin/python -m pydoc ua509t.protocol
```
