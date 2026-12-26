# Room-Acoustics Meter

Handheld RT60 (reverberation time) meter on the NUCLEO-L476RG with the PBL shield.
A hand clap is recorded through the onboard PDM microphone (DFSDM1 + DMA, 16 kHz,
1.5 s capture) and RT60 is computed by two algorithms:

1. Integer envelope, broadband T20
2. CMSIS-DSP STFT, octave bands, Schroeder integration and least-squares fit

## Layout

| Folder | Contents |
|---|---|
| `firmware/` | STM32CubeMX CMake project (`RoomAcoustics.ioc`), `App/` application code |
| `firmware/third_party/CMSIS-DSP` | git submodule, pinned to v1.16.2 |
| `core/` | portable C algorithms (no HAL), shared by firmware and host |
| `host/` | PC build of `core/` + tests |
| `tools/` | Python reference implementation, synthetic decays, UART capture |
| `data/` | recordings, measurements, synthetic test files |
| `docs/` | report and video |

## Build

```
git clone --recurse-submodules <repo-url>
cd firmware
cmake --preset Release
cmake --build --preset Release
STM32_Programmer_CLI -c port=SWD mode=UR -w build/Release/RoomAcoustics.elf -v -rst
```

`mode=UR` (connect under reset) is needed because SWD cannot attach while the MCU is in Stop 2.

Requires STM32CubeCLT (arm-none-eabi-gcc, CMake, Ninja). Release builds use `-O2`.

## Firmware configuration

| Item | Value |
|---|---|
| SYSCLK | 16 MHz listen/record/idle, 80 MHz processing (two-clock mode; MSI 4 MHz -> PLL) |
| PDM clock | always 2 MHz on PC2 (DFSDM divider = SYSCLK MHz / 2) |
| DFSDM filter | Sinc4, FOSR 125, IOSR 1, right shift 12 -> 16.000 kHz |
| UART | USART2 (ST-LINK VCP), 230400 baud |
| RTC | LSI, 1 Hz ck_spre, wakeup timer for Stop 2 idle |

## Using the meter

1. Press **BTN_UP**: the board wakes (if asleep) and listens; an amber dot circles on the LED matrix.
2. Clap loudly, 2–3 m from the board. 1.5 s are recorded (50 ms before the clap included).
3. Both algorithms run at 80 MHz; the matrix shows the result for 60 s:
   - **bar view**: one LED per 0.1 s of RT60, green = good (0.3–0.6 s), amber = dry or lively, red = echoey (≥ 1 s)
   - **band view** (BTN_DOWN): columns 500 Hz / 1 kHz / 2 kHz / 4 kHz; blinking = low confidence
4. Without a clap for 10 s: red blink, back to idle. Idle = Stop 2, LED_1 flashes every 5 s.

UART (ST-LINK VCP, 230400 8N1; send any byte first to wake the board from Stop 2):

| Key | Action |
|---|---|
| `r` / `f` | record on clap / record now |
| `d` | dump the last capture (binary, for `tools/uart_capture.py`) |
| `v` | bar / band view |
| `b` | benchmark: every algorithm stage 20× on the last capture (DWT cycles) |
| `p` / `z` | time per power mode (run, sleep listening, sleep idle, Stop 2) / reset |
| `c<MHz>` / `l<MHz>` | processing clock / listen-idle clock (80 48 32 24 16 4; `l0` = one clock) |
| `i` / `h` | clock info / help |

After each measurement the board prints alg 1 and alg 2 (per band, `?` = low confidence),
cycle counts, the rating and a `quality:` line (clipping, decay range, confident bands).

## Tools (Python, `pip install -r tools/requirements.txt`)

| Script | Purpose |
|---|---|
| `board_selftest.py` | checks clocks, captures, benchmark and Stop 2 wake over UART |
| `uart_capture.py` | record a clap, save WAV + plot + the board's results (`data/recordings/<room>/`) |
| `reference_rt60.py` | float64 reference of both algorithms (the C core is tested against it) |
| `synth_decay.py`, `validate_synthetic.py` | synthetic decays with known RT60, bias/spread over 10–20 decays |
| `make_expected.py` | expected values for the host tests (`host/`) |
| `profile_bench.py` | cycle table per stage + analytic operation counts |
| `freq_sweep.py` | cycles / wait states / fs at 80–4 MHz, energy vs clock (brief's model) |
| `energy_model.py` | energy per measurement, period and day (`--brief`: 0.5 mW/MHz, 15 µW) |
| `room_results.py` | real-room table (mean ± sd, Sabine, reference) from the recordings and `data/rooms.csv` |
| `report_pack.py` | all tables into `docs/report/data.md`, figures into `docs/report/figures/` |
| `make_zip.py` | submission zip of the core C files (`dist/`) |

Host tests (MSYS2 gcc): `cmake -S host -B host/build -G Ninja -DCMAKE_C_COMPILER=gcc`,
`cmake --build host/build`, `ctest --test-dir host/build`.
