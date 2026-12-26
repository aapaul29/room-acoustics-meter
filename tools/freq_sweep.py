"""Frequency sweep: measured cycles, time and sample rate per SYSCLK, energy
from the brief's model (0.5 mW/MHz active, 15 uW sleep).

No multimeter was available, so currents are not measured. What is measured
on the board at each clock (80 48 32 24 16 4 MHz, voltage range 1):
  - flash wait states set by the firmware
  - fs of a capture made at that clock (DFSDM divider = MHz / 2 keeps 2 MHz PDM)
  - DWT cycles of both algorithms (20 runs, UART `b`): fewer wait states at
    low clocks give fewer cycles for the same work
Energy per the guide's period (5 s Stop 2 idle + 3.5 s listen/capture +
processing), all at one clock, plus the firmware's two-clock mode (listen at
16 MHz, process at 80 MHz).

Usage:  python tools/freq_sweep.py [--clocks 80 48 32 24 16 4]
Output: data/measurements/freq_sweep.csv and freq_sweep.png
Takes ~3 minutes (the 4 MHz benchmark alone is about a minute).
"""
import argparse
import csv
import re
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "measurements"
P_ACTIVE_MW_PER_MHZ = 0.5
P_SLEEP_MW = 0.015
T_IDLE, T_LISTEN = 5.0, 3.5
LOW_MHZ = 16
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
TEXT, TEXT2 = "#191919", "#666666"


def talk(ser, cmd, until, timeout):
    ser.write(cmd)
    out, t = b"", time.time()
    while time.time() - t < timeout and not re.search(until, out):
        out += ser.read(4096)
    txt = out.decode(errors="replace")
    if not re.search(until.decode(), txt):
        sys.exit(f"no answer to {cmd!r} (waited {timeout} s):\n{txt}")
    return txt


def measure(ser, mhz):
    info = talk(ser, f"c{mhz}\n".encode(), rb"clock: .*\r\n", 5)
    if "unsupported" in info:
        sys.exit(info)
    ws = int(re.search(r"wait states (\d+)", info).group(1))
    cap = talk(ser, b"f", rb"rating:.*\r\n", 30)
    fs = float(re.search(r"fs ([\d.]+) Hz", cap).group(1))
    at = int(re.search(r"captured \(forced\) at (\d+) MHz", cap).group(1))
    bench = talk(ser, b"b", rb"bench end", 60 + 4 * 80 // mhz * 20)
    rows = {m[0]: int(m[1]) for m in re.findall(r"bench,([^,]+),(\d+),", bench)}
    return dict(mhz=mhz, captured_at_mhz=at, wait_states=ws, fs_hz=fs,
                alg1_cycles=rows["alg1"],
                alg2_cycles=rows["alg2 stft+bands"] + rows["alg2 schroeder+fit"])


def energy(r, listen_mhz=None):
    """mJ per period under the brief's model. Processing at r['mhz']."""
    lm = listen_mhz or r["mhz"]
    e_alg1 = P_ACTIVE_MW_PER_MHZ * r["alg1_cycles"] * 1e-6        # mW/MHz * cycles/1e6 = mJ
    e_alg2 = P_ACTIVE_MW_PER_MHZ * r["alg2_cycles"] * 1e-6
    e_listen = P_ACTIVE_MW_PER_MHZ * lm * T_LISTEN
    e_idle = P_SLEEP_MW * T_IDLE
    return e_alg1, e_alg2, e_listen, e_idle, e_alg1 + e_alg2 + e_listen + e_idle


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=230400)
    ap.add_argument("--clocks", type=int, nargs="*", default=[80, 48, 32, 24, 16, 4])
    a = ap.parse_args()
    try:
        ser = serial.Serial(a.port, a.baud, timeout=0.1)
    except serial.SerialException as e:
        sys.exit(f"cannot open {a.port}: {e}\nStop the VS Code Serial Monitor first.")
    res = []
    with ser:
        time.sleep(0.3)
        ser.write(b"\n")  # wake from Stop 2
        time.sleep(0.2)
        ser.reset_input_buffer()
        talk(ser, b"l0\n", rb"clock: .*\r\n", 5)  # one clock for everything
        try:
            for mhz in a.clocks:
                print(f"{mhz} MHz ...", flush=True)
                r = measure(ser, mhz)
                print(f"   WS {r['wait_states']}, fs {r['fs_hz']} Hz, alg1 {r['alg1_cycles']:,}, "
                      f"alg2 {r['alg2_cycles']:,} cycles")
                res.append(r)
        finally:
            talk(ser, b"c80\n", rb"clock: .*\r\n", 5)
            talk(ser, f"l{LOW_MHZ}\n".encode(), rb"clock: .*\r\n", 5)  # firmware default

    print(f"\n{'MHz':>4}{'WS':>4}{'fs Hz':>10}{'alg1 cyc':>11}{'alg2 cyc':>12}{'alg2 ms':>9}"
          f"{'E alg1 uJ':>11}{'E alg2 uJ':>11}{'E listen mJ':>13}{'E period mJ':>13}")
    for r in res:
        e1, e2, el, ei, et = energy(r)
        r.update(alg2_ms=r["alg2_cycles"] / r["mhz"] / 1000, e_alg1_uj=e1 * 1000,
                 e_alg2_uj=e2 * 1000, e_listen_mj=el, e_idle_uj=ei * 1000, e_period_mj=et)
        print(f"{r['mhz']:>4}{r['wait_states']:>4}{r['fs_hz']:>10.1f}{r['alg1_cycles']:>11,}"
              f"{r['alg2_cycles']:>12,}{r['alg2_ms']:>9.1f}{e1 * 1000:>11.0f}{e2 * 1000:>11.0f}"
              f"{el:>13.1f}{et:>13.1f}")
    fast = next((r for r in res if r["mhz"] == 80), None)
    if fast:
        *_, et2 = energy(fast, LOW_MHZ)
        *_, et80 = energy(fast)
        print(f"two-clock (listen {LOW_MHZ} MHz, process 80 MHz): {et2:.1f} mJ per period "
              f"vs {et80:.1f} mJ at 80 MHz only (-{100 * (1 - et2 / et80):.0f} %)")

    OUT.mkdir(parents=True, exist_ok=True)
    keys = list(res[0].keys())
    with open(OUT / "freq_sweep.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(res)
    plot(res, fast)
    print("\nsaved data/measurements/freq_sweep.csv and freq_sweep.png")


def style(ax, title, ylabel):
    ax.set_title(title, loc="left", color=TEXT, fontsize=11)
    ax.set_xlabel("SYSCLK (MHz)", color=TEXT2)
    ax.set_ylabel(ylabel, color=TEXT2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#cccccc")
    ax.tick_params(colors=TEXT2)
    ax.grid(color="#eeeeee", lw=0.8)
    ax.set_axisbelow(True)


def plot(res, fast):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    res = sorted(res, key=lambda r: r["mhz"])
    f = [r["mhz"] for r in res]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9, 3.6))
    ax1.plot(f, [r["alg2_cycles"] / 1e6 for r in res], color=BLUE, lw=2, marker="o", ms=6)
    for r in res:
        ax1.annotate(f"{r['wait_states']} WS", (r["mhz"], r["alg2_cycles"] / 1e6),
                     textcoords="offset points", xytext=(0, 8), ha="center",
                     fontsize=8, color=TEXT2)
    style(ax1, "Algorithm 2 cycles (measured)", "million cycles")

    ax2.plot(f, [r["e_listen_mj"] for r in res], color=BLUE, lw=2, marker="o", ms=6,
             label="listen 3.5 s")
    ax2.plot(f, [(r["e_alg1_uj"] + r["e_alg2_uj"]) / 1000 for r in res], color=ORANGE, lw=2,
             marker="s", ms=6, label="process (alg 1 + 2)")
    ax2.plot(f, [r["e_period_mj"] for r in res], color=AQUA, lw=2, marker="D", ms=6,
             label="period total")
    if fast:
        *_, et2 = energy(fast, LOW_MHZ)
        ax2.scatter([80], [et2], marker="*", s=140, color=TEXT, zorder=4,
                    label=f"two-clock ({LOW_MHZ} / 80 MHz)")
    ax2.set_yscale("log")
    style(ax2, "Energy per period (brief's model)", "mJ (log scale)")
    ax2.legend(frameon=False, fontsize=8)
    fig.text(0.01, 0.005, "Cycles, wait states and fs measured on the board; energy = "
             "0.5 mW/MHz active, 15 uW Stop 2 (no current measurement).",
             fontsize=8, color=TEXT2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(OUT / "freq_sweep.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
