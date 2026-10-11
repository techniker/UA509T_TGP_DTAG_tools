"""Command line entry point.

    python -m ua509t monitor --port /dev/ttyUSB0 --mode ewsd
    python -m ua509t monitor --simulate --mode s12
    python -m ua509t emulate --port /dev/ttyUSB1 --mode ewsd
    python -m ua509t ports
"""

from __future__ import annotations

import argparse
import sys
import time

from .protocol import CHECKSUM_ALGOS, SERIAL_SETTINGS, Mode, render_bytes


def cmd_monitor(args) -> int:
    """Start the TUI monitor on a serial port or the built-in simulator."""
    from .tui import UA509TApp
    if not args.port and not args.simulate:
        print("Bitte --port angeben oder --simulate verwenden.", file=sys.stderr)
        return 2
    UA509TApp(None if args.simulate else args.port, Mode(args.mode), args.checksum,
              args.rtscts, args.poll).run()
    return 0


def cmd_emulate(args) -> int:
    """Behave like the clock on a real serial port (for testing receivers)."""
    import serial
    from .emulator import ClockEmulator
    mode = Mode(args.mode)
    s = SERIAL_SETTINGS[mode]
    ser = serial.Serial(args.port, s.baudrate, s.bytesize, s.parity, s.stopbits, timeout=0.01)
    em = ClockEmulator(mode, args.checksum, args.test_data.encode("ascii"),
                       periodic=not args.no_periodic)
    print(f"Emuliere UA509T ({mode.label}, {s.describe()}) auf {args.port} – Strg+C beendet")
    try:
        while True:
            data = ser.read(64)
            if data:
                print(f"RX {render_bytes(data)}")
                em.receive(data)
            out = em.poll()
            if out:
                ser.write(out)
                if args.verbose:
                    print(f"TX {render_bytes(out)}")
            time.sleep(0.005)
    except KeyboardInterrupt:
        pass
    finally:
        ser.close()
    return 0


def cmd_ports(_args) -> int:
    """Print the serial ports known to the operating system."""
    from serial.tools import list_ports
    for p in list_ports.comports():
        print(f"{p.device:30s} {p.description}")
    return 0


def main(argv=None) -> int:
    """Parse the command line and run the selected sub-command.

    Returns the process exit code.
    """
    ap = argparse.ArgumentParser(prog="ua509t", description="UA509T TGP EWSD/S12 Werkzeug")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cs_choices = ["auto", "none", *CHECKSUM_ALGOS]

    m = sub.add_parser("monitor", help="TUI-Monitor für die Uhr")
    m.add_argument("--port", "-p", help="serielle Schnittstelle, z. B. /dev/ttyUSB0 oder COM3")
    m.add_argument("--mode", "-m", choices=[x.value for x in Mode], default="ewsd")
    m.add_argument("--simulate", action="store_true", help="eingebauten Uhren-Simulator verwenden")
    m.add_argument("--checksum", choices=cs_choices, default="auto",
                   help="EWSD-Prüfsummenverfahren (Standard: automatisch erkennen)")
    m.add_argument("--rtscts", action="store_true", help="Hardware-Handshake RTS/CTS")
    m.add_argument("--poll", type=float, default=5.0, help="Intervall der Auto-Abfrage in s")
    m.set_defaults(func=cmd_monitor)

    e = sub.add_parser("emulate", help="die Uhr auf einer seriellen Schnittstelle nachbilden")
    e.add_argument("--port", "-p", required=True)
    e.add_argument("--mode", "-m", choices=[x.value for x in Mode], default="ewsd")
    e.add_argument("--checksum", choices=list(CHECKSUM_ALGOS), default="xor")
    e.add_argument("--test-data", default="000000")
    e.add_argument("--no-periodic", action="store_true", help="nur auf Anfragen antworten")
    e.add_argument("--verbose", "-v", action="store_true")
    e.set_defaults(func=cmd_emulate)

    sub.add_parser("ports", help="serielle Schnittstellen auflisten").set_defaults(func=cmd_ports)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
