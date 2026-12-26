"""Board self-test: checks clocks, two-clock mode, captures, benchmark and
Stop 2 wake-up over UART. Run it once after flashing (Serial Monitor closed):

    python tools/board_selftest.py            # ~1.5 minutes
    python tools/board_selftest.py --quick    # skip the 4 MHz and Stop 2 tests

Prints PASS/FAIL per check and exits 1 if anything failed.
"""
import argparse
import re
import sys
import time

import serial

FAILS = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(name)


def talk(ser, cmd, until, timeout):
    if cmd:
        ser.write(cmd)
    out, t = b"", time.time()
    while time.time() - t < timeout and not re.search(until, out):
        out += ser.read(4096)
    return out.decode(errors="replace")


def info(ser):
    txt = talk(ser, b"i", rb"clock: .*\r\n", 3)
    m = re.search(r"SYSCLK (\d+) MHz, flash wait states (\d+), PDM divider (\d+), "
                  r"processing clock (\d+) MHz, listen/idle clock (\d+) MHz", txt)
    return tuple(int(x) for x in m.groups()) if m else None


def capture(ser, label, want_at, want_proc):
    txt = talk(ser, b"f", rb"rating:.*\r\n", 30)
    m = re.search(r"captured \(forced\) at (\d+) MHz.*fs ([\d.]+) Hz", txt)
    c = re.search(r"@ (\d+) MHz", txt)
    ok = bool(m and c)
    check(f"{label}: capture + both algorithms", ok, "" if ok else txt.strip()[-200:])
    if ok:
        at, fs, proc = int(m.group(1)), float(m.group(2)), int(c.group(1))
        check(f"{label}: recorded at {want_at} MHz", at == want_at, f"{at} MHz")
        check(f"{label}: fs = 16 kHz", abs(fs - 16000) < 10, f"{fs} Hz")
        cl = re.search(r"clipped (\d+), dc (-?\d+)", txt)
        check(f"{label}: quiet capture not clipped (mic settled)",
              bool(cl) and cl.group(1) == "0" and abs(int(cl.group(2))) < 2000,
              cl.group(0) if cl else "")
        check(f"{label}: processed at {want_proc} MHz", proc == want_proc, f"{proc} MHz")
        check(f"{label}: quality line", "quality:" in txt)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=230400)
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    try:
        ser = serial.Serial(a.port, a.baud, timeout=0.1)
    except serial.SerialException as e:
        sys.exit(f"cannot open {a.port}: {e}\nStop the VS Code Serial Monitor first.")
    with ser:
        time.sleep(0.3)
        ser.write(b"\n")
        time.sleep(0.3)
        ser.reset_input_buffer()

        print("defaults (two-clock mode)")
        i = info(ser)
        check("info answers", i is not None)
        if i is None:
            sys.exit("board does not answer: flashed? right port?")
        check("idle at 16 MHz, processing 80 MHz", i[0] == 16 and i[3] == 80 and i[4] == 16, str(i))
        check("PDM divider 8 at 16 MHz", i[2] == 8, str(i[2]))
        capture(ser, "default", 16, 80)
        check("back at 16 MHz after processing", info(ser)[0] == 16)
        txt = talk(ser, b"v", rb"view: \w+", 3)
        check("view toggle", "view: bands" in txt or "view: bar" in txt)

        print("benchmark")
        txt = talk(ser, b"b", rb"bench end", 60)
        m = re.search(r"sysclk_mhz=(\d+) wait_states=(\d+)", txt)
        check("benchmark at 80 MHz, 4 wait states", bool(m) and m.groups() == ("80", "4"),
              m.group(0) if m else txt[-200:])
        check("back at 16 MHz after benchmark", info(ser)[0] == 16)

        print("clock commands")
        talk(ser, b"c48\n", rb"clock: .*\r\n", 3)
        capture(ser, "process at 48", 16, 48)
        talk(ser, b"c80\n", rb"clock: .*\r\n", 3)
        talk(ser, b"l0\n", rb"clock: .*\r\n", 3)
        i = info(ser)
        check("l0: one clock, 80 MHz", i[0] == 80 and i[2] == 40, str(i))
        capture(ser, "one clock 80", 80, 80)
        if not a.quick:
            talk(ser, b"c4\n", rb"clock: .*\r\n", 5)
            i = info(ser)
            check("4 MHz (MSI): UART still works", i is not None and i[0] == 4, str(i))
            if i:
                check("PDM divider 2 at 4 MHz", i[2] == 2, str(i[2]))
                capture(ser, "one clock 4", 4, 4)
            talk(ser, b"c80\n", rb"clock: .*\r\n", 5)
        talk(ser, b"l16\n", rb"clock: .*\r\n", 3)
        i = info(ser)
        check("restored defaults 16/80", i and i[0] == 16 and i[3] == 80, str(i))

        if not a.quick:
            print("Stop 2 (waiting ~40 s with the UART quiet)")
            talk(ser, b"z", rb"reset", 3)
            txt = talk(ser, None, rb"idle: Stop 2", 45)
            check("enters Stop 2 after 30 s", "idle: Stop 2" in txt)
            time.sleep(6)  # at least one RTC wake-up
            ser.write(b"\n")
            txt = talk(ser, None, rb"wake: uart", 3)
            check("wakes on a UART byte", "wake: uart" in txt)
            i = info(ser)
            check("after wake: idle clock 16 MHz, divider 8", i and i[0] == 16 and i[2] == 8, str(i))
            capture(ser, "after Stop 2", 16, 80)
            txt = talk(ser, b"p", rb"power:.*\r\n", 3)
            m = re.search(r"stop2_ms=(\d+).*wakes_rtc=(\d+)", txt)
            check("power stats: Stop 2 time and RTC wakes", bool(m) and int(m.group(1)) > 0
                  and int(m.group(2)) > 0, m.group(0) if m else txt)

    print("\nALL PASS" if not FAILS else f"\n{len(FAILS)} FAILED: " + "; ".join(FAILS))
    print("Still check by hand: BTN_UP wakes from Stop 2 and starts a measurement; "
          "the bar fills from the bottom; BTN_DOWN switches the view.")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
