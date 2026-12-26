"""Phase 7: real-room results table and figure from the recordings.

Input
  data/recordings/<room>/*.wav     claps recorded with tools/uart_capture.py
  data/recordings/<room>/*.txt     the board's own results for each clap (written
                                   by uart_capture.py); without it the RT60 is
                                   computed from the WAV with tools/reference_rt60.py
                                   (same algorithms, C matches it within 0.3 %)
  data/rooms.csv                   one row per room, filled in by you:
      room            folder name under data/recordings
      length_m, width_m, height_m   room dimensions (Sabine volume and surface)
      alpha_mean      average absorption coefficient of all surfaces, e.g.
                      tiled bathroom 0.05, stairwell (concrete) 0.04,
                      empty room / hallway 0.10, furnished bedroom 0.25-0.30
                      (state your source; Sabine is a +-30 % plausibility check)
      reference_s     independent broadband RT60 (Room EQ Wizard T20 or a phone app)
      reference_source  e.g. "REW T20, laptop sweep" or "phone app XYZ"

Rules
  alg 1 mean/sd over the claps that gave an RT60; alg 2 per band over the
  claps where that band is confident (r >= 0.98, range >= 30 dB); n is shown.
  Claps with clipping are listed but not used.

Output
  data/measurements/results.csv             one row per room (the report table)
  data/measurements/results_recordings.csv  one row per clap
  data/measurements/rooms.png               per-band RT60 and broadband comparison
  printed: the table, distance check if claps have --distance, band plausibility

Usage:  python tools/room_results.py [--rooms bedroom bathroom stairwell]
"""
import argparse
import csv
import re
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "data" / "recordings"
OUT = ROOT / "data" / "measurements"
sys.path.insert(0, str(ROOT / "tools"))

BANDS = ["bb", "250", "500", "1000", "2000", "4000"]
# fixed categorical order (one hue per room), text inks
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#eeeeee"


# ---------------------------------------------------------------- per clap
def parse_board(txt):
    """Results from the board's lines, or None if they are not there."""
    lines = txt.read_text(errors="replace").splitlines()
    head = dict(kv.split("=", 1) for kv in lines[0].split() if "=" in kv) if lines else {}
    r = {"source": "board", "distance": head.get("distance_m") or "", "clipped": 0}
    a1 = a2 = None
    for ln in lines:
        if ln.startswith("captured"):
            m = re.search(r"clipped (\d+)", ln)
            r["clipped"] = int(m.group(1)) if m else 0
        elif ln.startswith("alg1:"):
            a1 = ln
        elif ln.startswith("alg2:"):
            a2 = ln
    if a1 is None or a2 is None:
        return None
    m = re.search(r"RT60\s*(-|[\d.]+)\s*s\s*\((T\d+), range (-?\d+) dB", a1)
    r["alg1"] = None if m.group(1) == "-" else float(m.group(1))
    r["alg1_method"], r["alg1_range"] = m.group(2), float(m.group(3))
    for name, val, q in re.findall(r"(bb|250|500|1000|2000|4000):\s*(-|[\d.]+)\s*(\??)", a2):
        r[name] = None if val == "-" else float(val)
        r[name + "_ok"] = val != "-" and q != "?"
    return r


def compute(wav):
    import numpy as np
    import reference_rt60 as ref

    x = ref.read_wav(wav)
    r1, r2 = ref.alg1(x), ref.alg2(x)
    r = {"source": "python", "distance": "", "alg1": r1["rt60"], "alg1_method": r1["method"],
         "alg1_range": r1["range_db"], "clipped": int(np.sum(np.abs(x) >= 32767))}
    for name in BANDS:
        r[name] = r2[name]["rt60"]
        r[name + "_ok"] = bool(r2[name]["ok"])
    return r


def clap_results(room):
    out = []
    for wav in sorted((REC / room).glob("*.wav")):
        txt = wav.with_suffix(".txt")
        r = parse_board(txt) if txt.exists() else None
        if r is None:
            r = compute(wav)
        r["room"], r["file"] = room, wav.name
        out.append(r)
    return out


# ---------------------------------------------------------------- per room
def mean_sd(v):
    if not v:
        return None, None
    return st.mean(v), (st.stdev(v) if len(v) > 1 else 0.0)


def sabine(row):
    try:
        l, w, h = (float(row[k]) for k in ("length_m", "width_m", "height_m"))
        alpha = float(row["alpha_mean"])
    except (KeyError, ValueError):
        return None, None
    v = l * w * h
    s = 2 * (l * w + l * h + w * h)
    return v, 0.161 * v / (s * alpha)


def fnum(v, nd=2):
    return "" if v is None else f"{v:.{nd}f}"


def pm(m, s):
    return "-" if m is None else f"{m:.2f} +/- {s:.2f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rooms", nargs="*", help="room folders (default: all in data/rooms.csv)")
    a = ap.parse_args()

    meta_path = ROOT / "data" / "rooms.csv"
    meta = {}
    if meta_path.exists():
        with open(meta_path, newline="") as f:
            meta = {row["room"]: row for row in csv.DictReader(f) if row.get("room")}
    rooms = a.rooms or [r for r in meta if (REC / r).is_dir()]
    if not rooms:
        sys.exit("no rooms: fill in data/rooms.csv (room = folder in data/recordings) "
                 "or pass --rooms")

    claps, table = [], []
    for room in rooms:
        cs = clap_results(room)
        if not cs:
            print(f"{room}: no recordings, skipped")
            continue
        claps += cs
        use = [c for c in cs if c["clipped"] == 0]
        row = meta.get(room, {})
        vol, sab = sabine(row)
        ref_s = float(row["reference_s"]) if row.get("reference_s") else None
        m1, s1 = mean_sd([c["alg1"] for c in use if c["alg1"] is not None])
        rec = {"room": room, "n_claps": len(cs), "n_used": len(use),
               "volume_m3": fnum(vol, 1), "sabine_s": fnum(sab), "reference_s": fnum(ref_s),
               "reference_source": row.get("reference_source", ""),
               "alg1_mean_s": fnum(m1), "alg1_sd_s": fnum(s1),
               "alg1_n": sum(c["alg1"] is not None for c in use)}
        for b in BANDS:
            v = [c[b] for c in use if c.get(b + "_ok")]
            m, s = mean_sd(v)
            rec[f"alg2_{b}_mean_s"], rec[f"alg2_{b}_sd_s"], rec[f"alg2_{b}_n"] = fnum(m), fnum(s), len(v)
        m2 = float(rec["alg2_bb_mean_s"]) if rec["alg2_bb_mean_s"] else None
        rec["alg1_err_pct"] = fnum(100 * (m1 / ref_s - 1), 1) if m1 and ref_s else ""
        rec["alg2_err_pct"] = fnum(100 * (m2 / ref_s - 1), 1) if m2 and ref_s else ""
        rec["_m"] = (m1, s1, m2, float(rec["alg2_bb_sd_s"] or 0), ref_s, sab)
        table.append(rec)
    if not table:
        sys.exit("no recordings found")

    OUT.mkdir(parents=True, exist_ok=True)
    keys = [k for k in table[0] if not k.startswith("_")]
    with open(OUT / "results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(table)
    ckeys = ["room", "file", "source", "distance", "clipped", "alg1", "alg1_method",
             "alg1_range"] + [x for b in BANDS for x in (b, b + "_ok")]
    with open(OUT / "results_recordings.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ckeys, extrasaction="ignore")
        w.writeheader()
        w.writerows(claps)

    # report table
    print(f"{'room':<12}{'V m3':>7}{'Sabine':>8}{'ref':>7}  {'alg1 mean+-sd':<14}"
          f"{'alg2 mean+-sd':<14}{'alg2 err':>9}{'n':>6}")
    for r in table:
        m1, s1, m2, s2, ref_s, sab = r["_m"]
        print(f"{r['room']:<12}{r['volume_m3']:>7}{r['sabine_s']:>8}{r['reference_s']:>7}  "
              f"{pm(m1, s1):<14}{pm(m2, s2):<14}"
              f"{(r['alg2_err_pct'] + ' %') if r['alg2_err_pct'] else '':>9}"
              f"{r['n_used']:>4}/{r['n_claps']}")
    print("\nper band, alg 2 mean (n confident claps):")
    print(f"{'room':<12}" + "".join(f"{b:>12}" for b in BANDS[1:]))
    for r in table:
        print(f"{r['room']:<12}" + "".join(
            f"{(r[f'alg2_{b}_mean_s'] or '-') + ' (' + str(r[f'alg2_{b}_n']) + ')':>12}"
            for b in BANDS[1:]))
        lo, hi = r["alg2_250_mean_s"], r["alg2_4000_mean_s"]
        if lo and hi:
            print(f"{'':<12}250 Hz vs 4 kHz: {float(lo) / float(hi):.2f}x "
                  "(hard rooms: low bands ring longer)")

    dist = [c for c in claps if c["distance"] and c["clipped"] == 0 and c["alg1"]]
    if dist:
        print("\ndistance check (alg 1 / alg 2 bb mean per distance):")
        for room in rooms:
            ds = sorted({c["distance"] for c in dist if c["room"] == room}, key=float)
            for d in ds:
                g = [c for c in dist if c["room"] == room and c["distance"] == d]
                m1, _ = mean_sd([c["alg1"] for c in g])
                m2, _ = mean_sd([c["bb"] for c in g if c.get("bb_ok")])
                print(f"  {room:<12}{d:>5} m  alg1 {fnum(m1)}  alg2 {fnum(m2) or '-'}  (n={len(g)})")
    plot(table)
    print(f"\nsaved data/measurements/results.csv, results_recordings.csv, rooms.png")


def plot(table):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9, 3.6), gridspec_kw={"width_ratios": [3, 2]})
    xb = list(range(len(BANDS) - 1))
    for i, r in enumerate(table):
        c = COLORS[i % len(COLORS)]
        pts = [(x, float(r[f"alg2_{b}_mean_s"]), float(r[f"alg2_{b}_sd_s"]))
               for x, b in zip(xb, BANDS[1:]) if r[f"alg2_{b}_mean_s"]]
        if pts:
            ax1.errorbar([p[0] for p in pts], [p[1] for p in pts], yerr=[p[2] for p in pts],
                         color=c, lw=2, marker="o", ms=6, capsize=3, label=r["room"])
    ax1.set_xticks(xb, ["250", "500", "1k", "2k", "4k"])
    ax1.set_xlabel("octave band (Hz)", color=TEXT2)
    ax1.set_ylabel("RT60 (s), alg 2 mean ± sd", color=TEXT2)
    ax1.set_title("RT60 per octave band", loc="left", color=TEXT, fontsize=11)
    ax1.set_ylim(bottom=0)
    ax1.legend(frameon=False)

    # broadband: per room (same colour as left), method = marker shape
    from matplotlib.lines import Line2D
    methods = [("alg 1", 0, "o"), ("alg 2", 2, "s"), ("reference", 4, "D"), ("Sabine", 5, "^")]
    for j, (name, k, mk) in enumerate(methods):
        for i, r in enumerate(table):
            m = r["_m"]
            if m[k] is not None:
                ax2.errorbar(i + (j - 1.5) * 0.17, m[k], yerr=m[k + 1] if k in (0, 2) else 0,
                             fmt=mk, ms=6, capsize=3, color=COLORS[i % len(COLORS)],
                             elinewidth=1.5)
    ax2.legend(handles=[Line2D([], [], ls="", marker=mk, color=TEXT2, label=n)
                        for n, _, mk in methods], frameon=False, fontsize=8)
    ax2.set_xticks(range(len(table)), [r["room"] for r in table])
    ax2.set_ylabel("broadband RT60 (s)", color=TEXT2)
    ax2.set_title("Broadband: board vs references", loc="left", color=TEXT, fontsize=11)
    ax2.set_ylim(bottom=0)
    for ax in (ax1, ax2):
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color("#cccccc")
        ax.tick_params(colors=TEXT2)
        ax.grid(color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(OUT / "rooms.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
