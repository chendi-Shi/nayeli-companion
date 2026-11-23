#!/usr/bin/env python3
"""Control the neck's two servos by taking over the PWM compare registers.

Does not touch flash: it halts the CPU and rewrites CMPAR0 / CMPAR2 of
TIMA_4. The timer keeps running while the core is halted, so the servos
hold whatever pulse width was last written.

  neck_ctl.py status
  neck_ctl.py pose <us0> <us2>        # hold a pose, CPU stays halted
  neck_ctl.py sweep [options]         # move ch0 back and forth, then hold
  neck_ctl.py release                 # reset, hand control back to firmware

Pulse widths are in microseconds. The firmware's own sweep uses
500..2500 us, so stay inside that unless you know the mechanics allow more.
"""
import argparse
import sys
import time

from pyocd.core.helpers import ConnectHelper

PROBE = "37FF71064E573436FE1A1043"
TARGET = "hc32f4a0xi"

TMRA4 = 0x4003AC00
PERAR = TMRA4 + 0x04
CMP0 = TMRA4 + 0x44
CMP2 = TMRA4 + 0x48

# Period is 4687 ticks and measures 20.00 ms on the wire -> 4.267 us per tick.
PERIOD_TICKS = 4687
PERIOD_US = 20000.0

SAFE_US = (500, 2500)


def ticks(us):
    return int(round(us * PERIOD_TICKS / PERIOD_US))


def micros(t):
    return t * PERIOD_US / PERIOD_TICKS


def connect(halted=True):
    session = ConnectHelper.session_with_chosen_probe(
        unique_id=PROBE,
        options={"target_override": TARGET, "connect_mode": "halt" if halted else "attach"},
    )
    session.open()
    return session


def read_state(target):
    return [target.read16(CMP0), target.read16(CMP2)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="show current pulse widths")

    p = sub.add_parser("pose", help="hold a pose (CPU halted)")
    p.add_argument("us0", type=float, help="channel 0 pulse width in us")
    p.add_argument("us2", type=float, help="channel 2 pulse width in us")

    s = sub.add_parser("sweep", help="sweep channel 0, hold channel 2")
    s.add_argument("--lo", type=float, default=700)
    s.add_argument("--hi", type=float, default=1300)
    s.add_argument("--us2", type=float, default=None, help="channel 2 width (default: keep)")
    s.add_argument("--step", type=float, default=25)
    s.add_argument("--delay", type=float, default=0.06)
    s.add_argument("--cycles", type=int, default=1)

    sub.add_parser("release", help="reset and return control to the firmware")

    args = ap.parse_args()

    if args.cmd == "status":
        session = connect(halted=False)
        c0, c2 = read_state(session.target)
        print(f"ch0 {c0:4d} ticks = {micros(c0):6.0f} us")
        print(f"ch2 {c2:4d} ticks = {micros(c2):6.0f} us")
        session.close()
        return

    if args.cmd == "release":
        session = connect(halted=False)
        session.target.reset()
        session.close()
        print("reset: firmware is in control again")
        return

    if args.cmd == "pose":
        for name, us in (("ch0", args.us0), ("ch2", args.us2)):
            if not SAFE_US[0] <= us <= SAFE_US[1]:
                sys.exit(f"{name}: {us:.0f} us is outside the firmware's own "
                         f"{SAFE_US[0]}..{SAFE_US[1]} us range; refusing")
        session = connect()
        t = session.target
        t.write16(CMP0, ticks(args.us0))
        t.write16(CMP2, ticks(args.us2))
        c0, c2 = read_state(t)
        print(f"holding ch0={micros(c0):.0f} us ch2={micros(c2):.0f} us  (Ctrl-C 交回固件)")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            session.target.reset()
        finally:
            session.close()
        return

    if args.cmd == "sweep":
        session = connect()
        t = session.target
        keep = t.read16(CMP2)
        us2 = args.us2 if args.us2 is not None else micros(keep)
        t.write16(CMP2, ticks(us2))
        pos = [args.lo, args.hi] * args.cycles
        path = []
        for i, end in enumerate(pos):
            start = micros(t.read16(CMP0)) if i == 0 else pos[i - 1]
            n = max(1, int(abs(end - start) / args.step))
            for k in range(n + 1):
                path.append(start + (end - start) * k / n)
        for us in path:
            t.write16(CMP0, ticks(us))
            time.sleep(args.delay)
        print(f"swept {len(path)} points, ch2 held at {us2:.0f} us")
        session.close()


if __name__ == "__main__":
    main()
