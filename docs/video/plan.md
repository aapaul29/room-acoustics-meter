# Video plan (≤ 60 s, console visible)

Two recordings, cut side by side: phone video of the board + screen recording of a
terminal (VS Code Serial Monitor at 230400 baud, or `python -m serial.tools.miniterm COM3 230400`).
Close the terminal before running any `tools/*.py` script (only one program can hold COM3).

| Time | Board (phone) | Terminal (screen recording) |
|---|---|---|
| 0–8 s | Board in hand; voice-over in one line | `i`: clocks (idle 16 MHz, processing 80 MHz) |
| 8–25 s | Dry room: press BTN_UP, amber dot circles, clap, short bar | `listening` → `captured at 16 MHz` → alg1 / alg2 lines, `rating:` |
| 25–42 s | Bathroom or stairwell: clap, long bar; press BTN_DOWN for the band columns | longer RT60, per-band values |
| 42–50 s | Weak clap (soft, close) | `quality: LOW RANGE ... result not reliable`; `cycles:` line alg 1 vs alg 2 |
| 50–60 s | All LEDs off, LED_1 flashes every 5 s | `idle: Stop 2` (appears 30 s after the last UART key: press nothing during that time, cut the wait), then the rooms figure for a second |

Tips: record the terminal at 1080p and enlarge the font; Stop 2 starts 30 s after
the last UART byte or 10 s after a result (whichever is later), so plan a cut there.
