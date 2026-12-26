# Room-Acoustics Meter

**Measure how long a room rings with one hand clap.** This is a handheld RT60 (reverberation time) meter
built on an STM32L476 (NUCLEO-L476RG + PBL shield). A clap is captured by the onboard PDM
microphone. Two algorithms then estimate RT60 on the microcontroller itself, broadband and per
octave band. The result appears on a small LED matrix and over UART.

![STM32L476](https://img.shields.io/badge/MCU-STM32L476%20Cortex--M4F-03234B)
![C99](https://img.shields.io/badge/core-portable%20C99-blue)
![CMSIS-DSP](https://img.shields.io/badge/DSP-CMSIS--DSP%201.16-green)
![tests](https://img.shields.io/badge/host%20tests-C%20vs%20Python%20reference-brightgreen)

## Demo

<!-- Paste the GitHub video URL on the next line (see "Adding the demo video" at the bottom). -->

https://github.com/user-attachments/assets/0a407307-1e81-4e47-bd8f-5d3805612fda


*Press the button, clap, and read the result: a bar of LEDs (one per 0.1 s of RT60, coloured by
rating) or a per-band view, plus the full numbers and cycle counts on the serial console.*

## What it does

- **Capture:** the PDM mic is filtered by DFSDM (Sinc4, 2 MHz → 16 kHz) and streamed into RAM by
  circular DMA. The CPU sleeps until a clap rises 20 dB above the measured noise floor. 1.5 s are
  recorded, including 50 ms from before the trigger.
- **Algorithm 1 (integer only):** 10 ms block energies, a log2 dB conversion built on a lookup table,
  and a T20 fit on the envelope. Runs in **3.5 ms**.
- **Algorithm 2 (CMSIS-DSP):** a 256-point STFT, octave bands from 250 Hz to 4 kHz, Schroeder backward
  integration and a least-squares fit per band, with a confidence flag. Runs in **62 ms**.
- **Low power:** the board listens at 16 MHz in Sleep, switches to 80 MHz only for the maths, and
  spends idle time in Stop 2 with an RTC heartbeat. The button or any UART byte wakes it up.

<p align="center">
  <img src="docs/report/figures/example_decay.png" width="860"
       alt="Left: algorithm 1 envelope of a clap in a stairwell, RT60 0.39 s. Right: algorithm 2 Schroeder curves per octave band, about 0.42 to 0.47 s.">
  <br><em>One clap in a stairwell. Left: algorithm 1's integer envelope. Right: algorithm 2's Schroeder decay curves per band.</em>
</p>

## Results

**Accuracy on synthetic decays** with known RT60 (0.3–2.5 s, 10–20 decays each): every bias is
below 3 %, and the C code matches the float64 Python reference within 0.3 % (alg 1) and 0.01 % (alg 2).

**Real rooms** (5 claps each, mean ± sd):

| Room | Algorithm 1 | Algorithm 2 (broadband) | Character |
|---|---|---|---|
| Bedroom | 0.24 ± 0.01 s | 0.25 ± 0.00 s | dry, flat across bands |
| Bathroom (tiled) | 0.34 ± 0.03 s | 0.36 ± 0.01 s | 0.56 s at 250 Hz, 0.27 s at 4 kHz |
| Stairwell | 0.38 ± 0.02 s | 0.44 ± 0.01 s | flat, about 0.41–0.46 s |

<p align="center">
  <img src="docs/report/figures/rooms.png" width="760"
       alt="RT60 per octave band for bedroom, bathroom and stairwell, and broadband comparison with Sabine estimates">
</p>

The Sabine estimates in the figure use guessed room dimensions and absorption values, so read
them as rough sanity checks, not as references.

**Performance** at 80 MHz, `-O2`, measured with DWT cycle counters (20 runs):

| Stage | Cycles | Time | Share of alg 2 |
|---|---|---|---|
| Algorithm 1 (whole) | 278,869 | 3.5 ms | |
| Algorithm 2: STFT + band sums | 4,573,601 | 57.2 ms | 92 % |
| … of which FFT | 3,304,596 | 41.3 ms | 66.5 % |
| Algorithm 2: Schroeder + fit | 397,817 | 5.0 ms | 8 % |
| **Algorithm 2 (whole)** | **4,971,418** | **62.1 ms** | 17.8× algorithm 1 |

**Clock frequency vs cycles:** a sweep over 80/48/32/24/16/4 MHz showed algorithm 2 needs about
10 % *fewer* cycles at 16 MHz than at 80 MHz, because flash runs with 0 wait states instead of 4.
Listening at 16 MHz and processing at 80 MHz cuts the modelled energy per measurement by about
**79 %** compared with running at 80 MHz throughout (0.5 mW/MHz active, 15 µW Stop 2 model).

<p align="center">
  <img src="docs/report/figures/freq_sweep.png" width="760" alt="Cycles and energy versus SYSCLK frequency">
</p>

## Hardware

- **NUCLEO-L476RG** (STM32L476RG, Cortex-M4F, 80 MHz, 1 MB flash, 128 KB RAM)
- **PBL shield:** PDM MEMS microphone (DFSDM1 channel 4), a 4×3 red/green LED matrix on SPI shift
  registers, and buttons
- USB to the ST-LINK for power, flashing and the virtual COM port

## Repository layout

| Folder | Contents |
|---|---|
| `firmware/` | STM32CubeMX CMake project (`RoomAcoustics.ioc`); application code in `App/` |
| `firmware/third_party/CMSIS-DSP` | git submodule, pinned to v1.16.2 |
| `core/` | portable C99 algorithms (no HAL), shared by firmware and host |
| `host/` | PC build of `core/` + tests against the Python reference |
| `tools/` | Python reference implementation, synthetic decays, UART capture, analysis |
| `data/` | recordings (WAV + plots), measurements, synthetic test files |
| `docs/` | figures, notes |

## Build and flash

```
git clone --recurse-submodules https://github.com/aapaul29/-room-acoustics-meter.git
cd -room-acoustics-meter/firmware
cmake --preset Release
cmake --build --preset Release
STM32_Programmer_CLI -c port=SWD mode=UR -w build/Release/RoomAcoustics.elf -v -rst
```

Requires STM32CubeCLT (arm-none-eabi-gcc, CMake, Ninja). Release builds use `-O2`.
`mode=UR` (connect under reset) is needed because SWD cannot attach while the MCU is in Stop 2.

Host tests (any gcc, e.g. MSYS2 on Windows):

```
cmake -S host -B host/build -G Ninja -DCMAKE_C_COMPILER=gcc
cmake --build host/build
ctest --test-dir host/build --output-on-failure
```

## Firmware configuration

| Item | Value |
|---|---|
| SYSCLK | 16 MHz listen/record/idle, 80 MHz processing (two-clock mode; MSI 4 MHz → PLL) |
| PDM clock | always 2 MHz on PC2 (DFSDM divider = SYSCLK MHz / 2) |
| DFSDM filter | Sinc4, FOSR 125, IOSR 1, right shift 12 → 16.000 kHz |
| UART | USART2 (ST-LINK VCP), 230400 baud, interrupt-driven RX |
| RTC | LSI, 1 Hz ck_spre, wake-up timer for Stop 2 idle |

## Using the meter

1. Press **BTN_UP**. The board wakes (if asleep) and listens; an amber dot circles the LED matrix.
2. Clap loudly, 2–3 m from the board. 1.5 s are recorded.
3. Both algorithms run at 80 MHz, and the matrix shows the result for 60 s:
   - **bar view:** one LED per 0.1 s of RT60. Green = good (0.3–0.6 s), amber = dry or lively,
     red = echoey (≥ 1 s).
   - **band view** (BTN_DOWN): columns 500 Hz / 1 kHz / 2 kHz / 4 kHz; a blinking column means
     low confidence.
4. Without a clap for 10 s the matrix blinks red and the board goes back to idle. In idle the
   board is in Stop 2 and LED_1 flashes every 5 s.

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

After each measurement the board prints:
- the results of alg 1 and alg 2 (per band; `?` = low confidence);
- cycle counts;
- the rating;
- a `quality:` line (clipping, decay range, confident bands).

## Tools (Python, `pip install -r tools/requirements.txt`)

| Script | Purpose |
|---|---|
| `board_selftest.py` | checks clocks, captures, benchmark and Stop 2 wake over UART |
| `uart_capture.py` | records a clap and saves WAV + plot + the board's results (`data/recordings/<room>/`) |
| `reference_rt60.py` | float64 reference of both algorithms (the C core is tested against it) |
| `synth_decay.py`, `validate_synthetic.py` | synthetic decays with known RT60; bias/spread over 10–20 decays |
| `make_expected.py` | expected values for the host tests (`host/`) |
| `profile_bench.py` | cycle table per stage + analytic operation counts |
| `freq_sweep.py` | cycles / wait states / fs from 80 to 4 MHz; energy vs clock |
| `energy_model.py` | energy per measurement, period and day |
| `room_results.py` | real-room table (mean ± sd, Sabine) from the recordings and `data/rooms.csv` |
| `report_pack.py` | collects all tables and figures |

## Lessons learned

- **Turn off the PDM clock before changing SYSCLK.** Otherwise the microphone briefly sees
  10 MHz and can go silent for seconds (the Sinc4 output then sits at its full-scale constant).
- **HAL refuses to reconfigure the main PLL while PLLSAI1 is running**, and it fails silently. The
  firmware writes PLLN/PLLR directly instead.
- **Polled UART RX loses bytes at low clocks while the CPU is in WFI.** An RXNE interrupt with a
  ring buffer fixed it.
- **Flash wait states matter:** the same FFT takes about 10 % fewer cycles at 16 MHz (0 WS) than at
  80 MHz (4 WS).

## Background

This started as the mini project for an Embedded Systems course. The goal was an original
application using peripherals and libraries that the labs did not cover (DFSDM + DMA, CMSIS-DSP),
with cycle profiling and an energy estimate.

## Adding the demo video

GitHub only plays videos inline that are uploaded through its web editor:

1. On github.com, open `README.md` and click the pencil (Edit).
2. Drag `Video.mp4` into the editor and wait for the upload. GitHub inserts a
   `https://github.com/user-attachments/assets/...` link (the limit is 10 MB on free accounts).
3. Move that link onto the `VIDEO_URL_HERE` line, then delete this section and commit.
