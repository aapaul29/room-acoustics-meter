# Submission checklist (deadline: Moodle, 23 Dec; hard limit 24 Dec 23:59)

Status: [x] done, [ ] still to do. **You** = needs you (recording, writing, uploading).

## Before the recordings (once, board connected)

- [x] Flash: `cd firmware`, `cmake --build --preset Release`, then
      `STM32_Programmer_CLI -c port=SWD mode=UR -w build/Release/RoomAcoustics.elf -v -rst`
- [x] `python tools/board_selftest.py`: must end with `ALL PASS`. If anything fails, send me the output.
  (24 Dec: ALL PASS, 45 checks, also from a cold reset.)
- [x] By hand: BTN_UP wakes the board from Stop 2 and starts listening; the bar fills from
      the bottom (else set `RATING_FLIP_Y 1` in `core/src/rating.c`); BTN_DOWN switches the view.

## Measurements (you)

- [x] Move `data/recordings/bedroom/library_clap1.*` and `clap_20261214_*` out of `bedroom/`
      (probably from the library session on 14 Dec) or delete them.
- [x] 3 rooms × 5 loud claps, 2–3 m from the board, same position:
      `python tools/uart_capture.py --room bedroom --distance 2.5` (repeat 5×, then bathroom, stairwell).
      Every run prints `quality:`. Repeat the clap if it says CLIPPED or LOW RANGE.
- [ ] Optional distance check: 2 claps at 1 m and 2 at 3 m in one room (`--distance 1` / `3`).
- [ ] Reference per room: Room EQ Wizard T20 (laptop sweep) or a phone RT60 app → `reference_s`
      in `data/rooms.csv`.
- [x] Room dimensions + mean absorption coefficient → `data/rooms.csv` (Sabine check).
- [x] With a real clap in the buffer: `python tools/profile_bench.py --capture r --label clap`.
- [x] `python tools/freq_sweep.py` (~3 min, board on USB, no clap needed). Done 24 Dec.
- [x] `python tools/room_results.py`, then `python tools/report_pack.py` → `docs/report/data.md`
      and `docs/report/figures/`.
- [ ] Optional: `python tools/make_expected.py` and the host tests (C core vs Python on the new WAVs).

## Brief requirements → where the evidence is

- [x] Fixed sample rate 16 kHz and fixed 1.5 s capture: `firmware/App/inc/config.h`,
      `core/inc/core_config.h`; table "Fixed parameters" in `docs/report/data.md`
- [x] Active mode (listen, capture, process, display) and sleep mode (Stop 2): `App/power.c`,
      `App/app.c`; UART shows `idle: Stop 2` / `wake: ...`; **show both in the video (you)**
- [x] Two algorithms: `core/src/rt60_simple.c` (alg 1), `stft_bands.c` + `schroeder.c` +
      `linfit.c` (alg 2)
- [x] Synthetic validation: `data/measurements/synthetic_validation.csv` (bias < 3.2 %)
- [x] Room validation table: `tools/room_results.py` (**needs your recordings**)
- [x] DWT cycles, time, op count, clock: `b` command, `tools/profile_bench.py`
      (**final run with a clap, you**)
- [x] Energy, active per algorithm vs sleep vs total per period, brief's 0.5 mW/MHz and 15 µW:
      `tools/energy_model.py --brief`
- [x] Frequency sweep: `tools/freq_sweep.py` (cycles, wait states and fs measured per clock;
      energy from the model, since there was no multimeter; say so in the report)
- [x] Two-clock strategy implemented (listen/idle 16 MHz, process 80 MHz), `l`/`c` commands
- [x] Bonus items to name in the report: own application; CMSIS-DSP (rfft, mult,
      cmplx_mag_squared); DFSDM + circular DMA; runtime clock switching / two-clock mode;
      the display holds its image while the MCU is in Stop 2; host unit tests vs a Python reference
- [ ] Report ≤ 1.5 pages PDF, **written by you**, + 2 snippets ≤ 12 lines (candidates:
      `docs/report/snippets.md`)
- [ ] Video ≤ 1 min, console visible (plan: `docs/video/plan.md`) (**you**)
- [x] Zip: `python tools/make_zip.py` → `dist/room-acoustics-meter_core.zip`
- [ ] Upload all three on Moodle, download once and open each file (**you**)
