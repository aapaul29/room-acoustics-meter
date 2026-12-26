"""Energy model of the RT60 meter: measured times x currents per power mode.

Times come from the board (DWT cycles, the `p` command), currents from you:
look them up in the STM32L476 datasheet or the STM32CubeMX Power Consumption
Calculator (or measure them on JP6 if you get a multimeter) and pass them in.
--current-source is printed on the figure so the report says where they came from.

Modes (MCU only, as seen on the IDD jumper JP6; LEDs/LED matrix not included):
  run           CPU active at 80 MHz (algorithms, UART output)
  sleep listen  WFI at 80 MHz with DFSDM + DMA running (waiting for / recording the clap)
  sleep idle    WFI at 80 MHz, mic off (result on the display, UART awake window)
  stop2         Stop 2 with RTC (idle between measurements)

--brief uses the brief's model instead of currents: active power 0.5 mW/MHz
(run, and also Sleep with the mic or display running, as the guide counts
listening as active), sleep power 15 uW (Stop 2). Under it the listen window is
3.5 s (0.3 s warm-up + 1.7 s wait + 1.5 s recording) unless --t-wait is given.

Examples:
  python tools/energy_model.py --brief
  python tools/energy_model.py --i-run 10 --i-sleep 3 --i-stop2-ua 2 \\
      --current-source "STM32L476 datasheet, Tables ..."
  python tools/energy_model.py ... --from-p "power: total_ms=75893 run_ms=277 ..."

Outputs: table on stdout, data/measurements/energy_model.csv and .png.
"""
import argparse
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "measurements"

# Measured on the board, 14 Dec (Release -O2, 80 MHz, phase 6 benchmark means). Override with options.
CYC_ALG1 = 279_070
CYC_ALG2 = 4_865_572      # phase 6 benchmark: STFT 4,568,428 + Schroeder/fit 297,144
RUN_OTHER_MS = 64.0       # rest of the run time per measurement (UART output)
RTC_WAKE_MS = 4.98        # awake per RTC wake (alive flash, in Sleep)

BLUE = "#257de0"
TEXT = "#191919"
TEXT2 = "#666666"


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--brief", action="store_true",
                   help="brief's model: 0.5 mW/MHz active, 15 uW sleep (no currents needed)")
    g = p.add_argument_group("currents (look these up yourself; not with --brief)")
    g.add_argument("--i-run", type=float, help="Run at 80 MHz, mA")
    g.add_argument("--i-sleep", type=float,
                   help="Sleep, mic off, at the listen/idle clock (--listen-mhz), mA")
    g.add_argument("--i-listen", type=float,
                   help="Sleep with DFSDM + DMA running, mA (default: --i-sleep)")
    g.add_argument("--i-stop2-ua", type=float, help="Stop 2 with RTC, uA")
    g.add_argument("--current-source",
                   help='where the currents come from, e.g. "STM32L476 datasheet"')
    p.add_argument("--vdd", type=float, default=3.3, help="supply voltage, V")
    p.add_argument("--f-mhz", type=float, default=80.0, help="processing clock")
    p.add_argument("--listen-mhz", type=float, default=16.0,
                   help="clock while listening/recording (firmware default 16: two-clock "
                        "mode; 80 = one clock). With currents, --i-listen must be for this clock")
    p.add_argument("--cyc-alg1", type=int, default=CYC_ALG1)
    p.add_argument("--cyc-alg2", type=int, default=CYC_ALG2)
    p.add_argument("--t-wait", type=float,
                   help="time from button press to clap, s")
    p.add_argument("--run-other-ms", type=float, default=RUN_OTHER_MS)
    p.add_argument("--rtc-wake-ms", type=float, default=RTC_WAKE_MS)
    p.add_argument("--rtc-period", type=float, default=5.0, help="RTC wake period, s")
    p.add_argument("--display-s", type=float, default=60.0, help="result shown, s")
    p.add_argument("--display-awake-s", type=float, default=10.0,
                   help="of which the MCU is awake; the rest it is in Stop 2")
    p.add_argument("--per-day", type=int, default=10, help="measurements per day")
    p.add_argument("--battery-mah", type=float, default=2500.0)
    p.add_argument("--from-p", help="a `power:` line from the board: energy of that interval")
    a = p.parse_args()
    if a.brief:
        i_active = 0.5 * a.f_mhz / a.vdd           # mW / V = mA
        a.i_run = i_active
        a.i_listen = a.i_sleep = 0.5 * a.listen_mhz / a.vdd  # firmware idles at the low clock
        a.i_stop2_ua = 15.0 / a.vdd
        a.current_source = "brief's model, 0.5 mW/MHz active, 15 uW sleep"
        if a.t_wait is None:
            a.t_wait = 1.7
    else:
        missing = [n for n in ("i_run", "i_sleep", "i_stop2_ua", "current_source")
                   if getattr(a, n) is None]
        if missing:
            p.error("give --brief, or all of --i-run --i-sleep --i-stop2-ua --current-source")
    if a.t_wait is None:
        a.t_wait = 2.0
    return a


def measurement_phases(a, i_listen):
    """(name, mode, seconds, mA) for one measurement, button press to display off."""
    f = a.f_mhz * 1e6
    lmhz = f"{a.listen_mhz:g} MHz"
    return [
        (f"warm-up + wait ({lmhz})", "sleep listen", 0.3 + a.t_wait, i_listen),
        (f"recording 1.5 s ({lmhz})", "sleep listen", 1.5, i_listen),
        ("algorithm 1", "run", a.cyc_alg1 / f, a.i_run),
        ("algorithm 2", "run", a.cyc_alg2 / f, a.i_run),
        ("UART output", "run", a.run_other_ms / 1000, a.i_run),
        (f"display, MCU awake ({lmhz})", "sleep idle", a.display_awake_s, a.i_sleep),
        ("display, MCU in Stop 2", "stop2", a.display_s - a.display_awake_s,
         a.i_stop2_ua / 1000),
    ]


def from_p(a, i_listen, line):
    kv = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", line)}
    i_stop = a.i_stop2_ua / 1000
    rows = [("run", kv["run_ms"], a.i_run), ("sleep listen", kv["sleep_listen_ms"], i_listen),
            ("sleep idle", kv["sleep_idle_ms"], a.i_sleep), ("stop2", kv["stop2_ms"], i_stop)]
    total_s = kv["total_ms"] / 1000
    print(f"interval {total_s:.1f} s from the board's `p` counters:")
    print(f"  {'mode':<13}{'time s':>9}{'share':>8}{'mA':>9}{'mJ':>10}")
    e_sum = 0.0
    for mode, ms, ma in rows:
        e = a.vdd * ma * ms / 1000
        e_sum += e
        print(f"  {mode:<13}{ms / 1000:>9.3f}{ms / kv['total_ms']:>8.1%}{ma:>9.4f}{e:>10.3f}")
    print(f"  total {e_sum:.3f} mJ, average current {e_sum / a.vdd / total_s:.4f} mA")


def main():
    a = parse_args()
    i_listen = a.i_listen if a.i_listen is not None else a.i_sleep
    if a.from_p:
        from_p(a, i_listen, a.from_p)
        return

    ph = measurement_phases(a, i_listen)
    mj = lambda s, ma: a.vdd * ma * s  # V * mA * s = mJ
    print(f"one measurement (Vdd {a.vdd} V, currents: {a.current_source})")
    print(f"  {'phase':<30}{'mode':<14}{'time':>11}{'mA':>8}{'mJ':>10}")
    rows = []
    for name, mode, s, ma in ph:
        e = mj(s, ma)
        rows.append((name, mode, s, ma, e))
        t = f"{s * 1000:.1f} ms" if s < 1 else f"{s:.2f} s"
        print(f"  {name:<30}{mode:<14}{t:>11}{ma:>8.3f}{e:>10.3f}")
    e_meas = sum(r[4] for r in rows)
    t_meas = sum(r[2] for r in rows)
    e1, e2 = rows[2][4], rows[3][4]
    print(f"  total {e_meas:.2f} mJ in {t_meas:.1f} s; algorithm 2 costs {e2 / e1:.1f}x "
          f"algorithm 1 ({e2:.3f} vs {e1:.4f} mJ)")

    # the guide's period: 5 s idle in Stop 2 + one measurement
    e_idle5 = mj(a.rtc_period, a.i_stop2_ua / 1000)
    e_active = sum(r[4] for r in rows if r[1] != "stop2")
    print(f"  period = {a.rtc_period:.0f} s Stop 2 ({e_idle5 * 1000:.1f} uJ) + one measurement: "
          f"{e_meas + e_idle5:.2f} mJ, sleep share {e_idle5 / (e_meas + e_idle5):.4%}")
    e_listen = rows[0][4] + rows[1][4]
    print(f"  listening {e_listen:.2f} mJ vs processing {e1 + e2:.3f} mJ: "
          f"{e_listen / (e1 + e2):.0f}x")
    if a.brief and a.listen_mhz != a.f_mhz:
        low = e_listen + rows[5][4]  # listening + awake display, at the low clock
        e_one = e_meas + low * (a.f_mhz / a.listen_mhz - 1)
        print(f"  two-clock: waiting/listening/idle at {a.listen_mhz:g} instead of "
              f"{a.f_mhz:g} MHz: {e_meas:.1f} vs {e_one:.1f} mJ per measurement "
              f"(-{100 * (1 - e_meas / e_one):.0f} %)")
    del e_active

    # one day: N measurements, the rest Stop 2 with RTC wakes
    t_idle = 86400 - a.per_day * t_meas
    n_wakes = t_idle / a.rtc_period
    t_wake = n_wakes * a.rtc_wake_ms / 1000
    day = [
        (f"{a.per_day} measurements", e_meas * a.per_day),
        ("Stop 2 idle", mj(t_idle - t_wake, a.i_stop2_ua / 1000)),
        (f"RTC wakes ({n_wakes:.0f})", mj(t_wake, a.i_sleep)),
    ]
    e_day = sum(e for _, e in day)
    mah_day = e_day / a.vdd / 3600
    print(f"\none day ({a.per_day} measurements):")
    for name, e in day:
        print(f"  {name:<24}{e:>10.2f} mJ  {e / e_day:>6.1%}")
    print(f"  total {e_day:.1f} mJ = {mah_day:.4f} mAh/day, average {mah_day / 24 * 1000:.2f} uA")
    print(f"  {a.battery_mah:.0f} mAh battery: {a.battery_mah / mah_day:.0f} days "
          "(ideal: no regulator losses or self-discharge)")

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "energy_model.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["section", "item", "mode", "time_s", "current_mA", "energy_mJ"])
        for name, mode, s, ma, e in rows:
            w.writerow(["measurement", name, mode, f"{s:.6f}", ma, f"{e:.6f}"])
        for name, e in day:
            w.writerow(["day", name, "", "", "", f"{e:.6f}"])
        w.writerow(["meta", "current source", a.current_source, "", "", ""])
    plot(a, rows, day)
    print(f"\nsaved {(OUT / 'energy_model.csv').relative_to(ROOT)} and .png")


def fmt(v):
    return f"{v:,.0f}" if v >= 100 else f"{v:.3g}"


def bars(ax, labels, values, title):
    # dot plot: values span several decades, so a log axis; bars on a log axis
    # would have no meaningful zero, dots do not pretend to.
    y = list(range(len(labels)))[::-1]
    ax.scatter(values, y, s=64, color=BLUE, zorder=3)
    ax.set_yticks(y, labels, color=TEXT)
    ax.set_ylim(-0.6, len(labels) - 0.4)
    ax.set_xscale("log")
    ax.set_xlabel("energy (mJ, log scale)", color=TEXT2)
    ax.set_title(title, loc="left", color=TEXT, fontsize=11)
    for yi, v in zip(y, values):
        ax.text(v * 1.35, yi, f"{fmt(v)} mJ", va="center", color=TEXT, fontsize=9)
    ax.set_xlim(min(values) / 3, max(values) * 12)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#cccccc")
    ax.tick_params(colors=TEXT2)
    ax.grid(axis="both", color="#eeeeee", linewidth=0.8)
    ax.set_axisbelow(True)


def plot(a, rows, day):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(7, 5.6),
                                   gridspec_kw={"height_ratios": [len(rows), len(day)]})
    bars(ax1, [r[0] for r in rows], [r[4] for r in rows], "Energy of one measurement")
    bars(ax2, [d[0] for d in day], [d[1] for d in day],
         f"Energy per day ({a.per_day} measurements)")
    fig.text(0.01, 0.005, f"Times measured on the board; currents: {a.current_source}. "
             f"MCU only (IDD), Vdd {a.vdd} V.", fontsize=8, color=TEXT2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "energy_model.png", dpi=200)


if __name__ == "__main__":
    main()
