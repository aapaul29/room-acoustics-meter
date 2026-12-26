"""Phase 6: run the board's benchmark (UART `b`) and build the profiling table.

The board runs each stage BENCH_RUNS (20) times on its last capture and prints
mean / sd / min / max cycles (DWT). This script adds time at SYSCLK, the share
of algorithm 2, an analytic operation count and operations per cycle, and
saves data/measurements/profiling_<label>.csv.

Algorithm 1 and the STFT do the same work for every input; Schroeder and the
fit depend on the decay (how many frames are fitted), so benchmark a real
clap for the report:  --capture r  (then clap), or record first with
uart_capture.py and use --capture none.

Operation counts (arithmetic ops; int->float, multiply, add, shift, compare
each count 1, a multiply-accumulate counts 2), N = 256, 186 frames:
  alg 1      per sample: high-pass 5 + energy MAC 2 = 7; per 10 ms block about
             20 for the dB conversion and envelope (150 blocks)
  convert    N per frame (int16 -> float)
  window     N multiplies per frame
  fft        real FFT ~ 2.5 N log2 N flops per frame (the guide's butterfly
             count, (N/2) log2 N = 1024 radix-2 butterflies, is also printed)
  magnitude  (N/2 - 1) x 3 + 2 per frame
  band sums  one add per summed bin: 176 per frame
Schroeder + fit is dominated by log10f calls and not counted.
"""
import argparse
import csv
import math
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "measurements"

N, FRAMES, SAMPLES, BLOCKS = 256, 186, 24000, 150
BAND_BINS = (91 - 3) + (6 - 3) + (12 - 6) + (23 - 12) + (46 - 23) + (91 - 46)
OPS = {
    "alg1": SAMPLES * 7 + BLOCKS * 20,
    "convert": FRAMES * N,
    "window": FRAMES * N,
    "fft": round(FRAMES * 2.5 * N * math.log2(N)),
    "magnitude": FRAMES * ((N // 2 - 1) * 3 + 2),
    "band sums": FRAMES * BAND_BINS,
}
OPS["alg2 stft+bands"] = sum(OPS[k] for k in ("convert", "window", "fft", "magnitude", "band sums"))
BUTTERFLIES = FRAMES * (N // 2) * int(math.log2(N))


def talk(ser, cmd, until, timeout):
    ser.write(cmd)
    out, t = b"", time.time()
    while time.time() - t < timeout and until not in out:
        out += ser.read(4096)
    return out.decode(errors="replace")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", default="COM3")
    p.add_argument("--baud", type=int, default=230400)
    p.add_argument("--capture", choices=["none", "f", "r"], default="none",
                   help="record before the benchmark: f = now, r = on clap")
    p.add_argument("--label", default="clap", help="name for the CSV (e.g. clap, noise)")
    a = p.parse_args()

    try:
        ser = serial.Serial(a.port, a.baud, timeout=0.1)
    except serial.SerialException as e:
        sys.exit(f"cannot open {a.port}: {e}\nStop the VS Code Serial Monitor first.")
    with ser:
        time.sleep(0.3)
        ser.write(b"\n")  # wake from Stop 2
        time.sleep(0.2)
        ser.reset_input_buffer()
        if a.capture != "none":
            print("clap now!" if a.capture == "r" else "recording...")
            txt = talk(ser, a.capture.encode(), b"rating:", 15)
            print("".join(l + "\n" for l in txt.splitlines() if l.startswith(("alg", "rating", "timeout"))))
        txt = talk(ser, b"b", b"bench end", 30)
    if "no capture" in txt:
        sys.exit("the board has no capture: use --capture f or --capture r")

    rows, mhz = {}, 80
    for line in txt.splitlines():
        if line.startswith("bench: runs="):
            kv = dict(x.split("=") for x in line.split()[1:])
            mhz, runs = int(kv["sysclk_mhz"]), int(kv["runs"])
        elif line.startswith("bench,") and not line.startswith("bench,stage"):
            _, name, mean, sd10, mn, mx = line.strip().split(",")
            rows[name] = (int(mean), int(sd10) / 10, int(mn), int(mx))
    if "alg1" not in rows:
        sys.exit("no benchmark output:\n" + txt)

    alg2 = rows["alg2 stft+bands"][0] + rows["alg2 schroeder+fit"][0]
    order = ["alg1", "alg2 stft+bands", "convert", "window", "fft", "magnitude",
             "band sums", "alg2 schroeder+fit", "fit"]
    print(f"{runs} runs at {mhz} MHz (-O2, FPU), cycles from the DWT counter")
    print(f"{'stage':<21}{'mean cyc':>11}{'sd':>8}{'time us':>10}{'% alg2':>8}"
          f"{'ops':>11}{'ops/cyc':>9}")
    out_rows = []
    for name in order:
        mean, sd, mn, mx = rows[name]
        us = mean / mhz
        share = "" if name == "alg1" else f"{100 * mean / alg2:.1f}"
        ops = OPS.get(name)
        opc = f"{ops / mean:.2f}" if ops and mean else ""
        indent = "  " if name in ("convert", "window", "fft", "magnitude", "band sums", "fit") else ""
        print(f"{indent + name:<21}{mean:>11,}{sd:>8.1f}{us:>10.0f}{share:>8}"
              f"{(f'{ops:,}' if ops else ''):>11}{opc:>9}")
        out_rows.append([name, mean, sd, mn, mx, f"{us:.1f}", share, ops or "", opc])
    print(f"{'alg2 total':<21}{alg2:>11,}{'':>8}{alg2 / mhz:>10.0f}{100.0:>8.1f}")
    print(f"alg2 / alg1 = {alg2 / rows['alg1'][0]:.1f}x;  FFT = {BUTTERFLIES:,} radix-2 "
          f"butterflies, {rows['fft'][0] / BUTTERFLIES:.1f} cycles each")
    split = sum(rows[k][0] for k in ("convert", "window", "fft", "magnitude", "band sums"))
    print(f"stage split sums to {split:,} vs {rows['alg2 stft+bands'][0]:,} uninstrumented "
          f"(+{100 * (split / rows['alg2 stft+bands'][0] - 1):.2f} % timer overhead)")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"profiling_{a.label}.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stage", "mean_cycles", "sd_cycles", "min", "max", "time_us",
                    "pct_of_alg2", "ops_analytic", "ops_per_cycle"])
        w.writerows(out_rows)
        w.writerow(["alg2 total", alg2, "", "", "", f"{alg2 / mhz:.1f}", "100", "", ""])
        w.writerow(["meta", f"runs={runs}", f"sysclk_mhz={mhz}", "-O2", "FPU hard",
                    "ARM_MATH_LOOPUNROLL", "prefetch on", "", ""])
    print(f"\nsaved {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
