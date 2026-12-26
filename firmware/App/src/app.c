/**
 * @file app.c
 * @brief Application main loop.
 *
 * Start a measurement with BTN_UP (PC13, EXTI) or over UART:
 *   r  listen, capture 1.5 s when a clap is detected
 *   f  capture 1.5 s right away (no trigger), for a noise recording
 *   d  dump the last capture: "DUMP <fs> <n> <sum>\r\n", n int16 LE, "\r\nEND\r\n"
 *   b  benchmark: each algorithm stage BENCH_RUNS times on the last capture
 *   p  time per power mode, z  reset those counters
 *   v  switch the matrix between bar and band view (also BTN_DOWN)
 *   c<MHz>  processing/idle clock (80 48 32 24 16 4), e.g. "c16\n"
 *   l<MHz>  clock for everything but processing, l0 = one clock (default 16)
 *   i  info: clocks, wait states, PDM divider
 *   h  help
 * After each capture both RT60 algorithms run, timed with the DWT counter;
 * the rating goes to the LED matrix. tools/uart_capture.py saves a WAV.
 */
#include "app.h"

#include <math.h>
#include <stdio.h>

#include "clock.h"
#include "config.h"
#include "display.h"
#include "main.h"
#include "mic.h"
#include "power.h"
#include "profile.h"
#include "rating.h"
#include "rt60.h"
#include "rt60_prof.h"

extern DFSDM_Channel_HandleTypeDef hdfsdm1_channel3;
extern DFSDM_Filter_HandleTypeDef hdfsdm1_filter0;
extern UART_HandleTypeDef huart2;

#define DEBOUNCE_MS 250u

static volatile bool btn_up_flag; /* set by the PC13 EXTI interrupt */

static void print_help(void) {
  printf("commands: r = record on clap (or BTN_UP), f = record now, d = dump,"
         " v = bar/band view (or BTN_DOWN), b = benchmark, p = power stats,"
         " z = reset stats, c<MHz> = clock, l<MHz> = listen clock, i = info,"
         " h = help\r\n");
}

static void print_info(void) {
  printf("clock: SYSCLK %lu MHz, flash wait states %lu, PDM divider %lu,"
         " processing clock %lu MHz, listen/idle clock %lu MHz\r\n",
         (unsigned long)clock_mhz(), (unsigned long)clock_wait_states(),
         (unsigned long)hdfsdm1_channel3.Init.OutputClock.Divider,
         (unsigned long)clock_run_mhz,
         (unsigned long)clock_idle_mhz());
}

/* EXTI callback from HAL_GPIO_EXTI_IRQHandler (stm32l4xx_it.c). */
void HAL_GPIO_EXTI_Callback(uint16_t pin) {
  static uint32_t last;
  if (pin == BTN_UP_Pin && HAL_GetTick() - last >= DEBOUNCE_MS) {
    last = HAL_GetTick();
    btn_up_flag = true;
  }
}

/* BTN_DOWN is polled: true once per press (active low). */
static bool btn_down_pressed(void) {
  static bool was_down;
  static uint32_t last;
  bool down = HAL_GPIO_ReadPin(BTN_DOWN_GPIO_Port, BTN_DOWN_Pin) == GPIO_PIN_RESET;
  bool pressed = down && !was_down && HAL_GetTick() - last >= DEBOUNCE_MS;
  if (down != was_down) {
    last = HAL_GetTick();
    was_down = down;
  }
  return pressed;
}

/* Digits after a command letter ("c16\n"), up to 200 ms; 0 if none. */
static uint32_t uart_number(void);

/* UART RX: interrupt into a small ring buffer. Polling lost bytes at the low
 * clocks (the CPU sits in WFI until the next SysTick while a command's
 * following bytes arrive every 43 us). No CubeMX handler: the startup file's
 * weak USART2_IRQHandler is overridden here. */
#define RX_BUF 64u
static volatile uint8_t rx_buf[RX_BUF];
static volatile uint32_t rx_head, rx_tail;

void USART2_IRQHandler(void) {
  USART_TypeDef *u = huart2.Instance;
  if (u->ISR & USART_ISR_ORE) {
    u->ICR = USART_ICR_ORECF;
  }
  if (u->ISR & USART_ISR_RXNE) {
    uint8_t b = (uint8_t)(u->RDR & 0xFFu);
    uint32_t next = (rx_head + 1u) % RX_BUF;
    if (next != rx_tail) {
      rx_buf[rx_head] = b;
      rx_head = next;
    }
  }
}

static void app_uart_rx_enable(void) {
  SET_BIT(huart2.Instance->CR1, USART_CR1_RXNEIE);
  HAL_NVIC_SetPriority(USART2_IRQn, 2, 0);
  HAL_NVIC_EnableIRQ(USART2_IRQn);
}

/* Non-blocking read of one received byte, -1 if none. */
static int uart_getc(void) {
  if (rx_tail == rx_head) {
    return -1;
  }
  int c = rx_buf[rx_tail];
  rx_tail = (rx_tail + 1u) % RX_BUF;
  power_activity();
  return c;
}

static uint32_t uart_number(void) {
  uint32_t v = 0, t0 = HAL_GetTick();
  while (HAL_GetTick() - t0 < 200u) {
    int c = uart_getc();
    if (c < 0) {
      continue;
    }
    if (c < '0' || c > '9') {
      break;
    }
    v = v * 10u + (uint32_t)(c - '0');
    t0 = HAL_GetTick();
  }
  return v;
}

static void print_db(const char *name, int32_t x10) {
  int32_t a = x10 < 0 ? -x10 : x10;
  printf("%s%s%ld.%ld", name, x10 < 0 ? "-" : "", (long)(a / 10),
         (long)(a % 10));
}

static void print_capture(void) {
  const mic_stats_t *s = mic_stats();
  printf("captured%s at %lu MHz: trigger block %lu, fs %lu.%lu Hz, peak %d,"
         " raw24 max %ld, clipped %lu, dc %d\r\n",
         s->forced ? " (forced)" : "", (unsigned long)clock_mhz(),
         (unsigned long)s->trig_block,
         (unsigned long)(s->fs_x10 / 10u), (unsigned long)(s->fs_x10 % 10u),
         s->peak_abs, (long)s->raw_max_abs, (unsigned long)s->clipped, s->dc);
  print_db("  noise ", s->noise_dbfs_x10);
  print_db(" dBFS, peak ", s->peak_dbfs_x10);
  print_db(" dBFS, range ", s->peak_dbfs_x10 - s->noise_dbfs_x10);
  printf(" dB (10 ms blocks)\r\n");
}

static void print_rt(const char *name, int32_t ms, bool ok) {
  printf(" %s%s", name, name[0] ? ":" : "");
  if (ms < 0) {
    printf("-%s", ok ? "" : "?");
  } else {
    printf("%ld.%02ld%s", (long)(ms / 1000), (long)(ms % 1000 / 10),
           ok ? "" : "?");
  }
}

/* One line that says whether the measurement can be trusted, and why not. */
static void print_quality(const rt60_simple_t *s, const rt60_bands_t *b) {
  const mic_stats_t *st = mic_stats();
  uint32_t weak = 0;
  for (uint32_t k = 0; k < RT60_NBANDS; k++) {
    weak += b->band[k].ok ? 0u : 1u;
  }
  int32_t range_db = s->range_q8 / 256;
  bool problem = false;
  printf("quality:");
  if (st->clipped > 0u) {
    printf(" CLIPPED (%lu samples): clap softer or further away;",
           (unsigned long)st->clipped);
    problem = true;
  }
  if (range_db < 35) {
    printf(" LOW RANGE %ld dB (< 35 dB for T20%s): clap louder, 2-3 m away,"
           " quieter room;",
           (long)range_db, range_db < 25 ? ", < 25 dB even for T15" : "");
    problem = true;
  }
  if (weak > 0u) {
    printf(" %lu of %u bands low confidence (r < 0.98 or < 30 dB);",
           (unsigned long)weak, RT60_NBANDS);
    problem = problem || !b->band[0].ok;
  }
  printf(problem ? " result not reliable\r\n" : " ok\r\n");
}

/* Run both algorithms on the capture and print results and cycle counts. */
static void process(void) {
  const int16_t *x = mic_buffer();
  rt60_simple_t s;
  rt60_bands_t b;
  uint32_t c1, c2a, c2b;
  {
    PROF_START();
    rt60_simple(x, CAPTURE_SAMPLES, &s);
    c1 = PROF_STOP();
  }
  {
    PROF_START();
    rt60_stft_bands(x, CAPTURE_SAMPLES);
    c2a = PROF_STOP();
  }
  {
    PROF_START();
    for (uint32_t k = 0; k < RT60_NBANDS; k++) {
      rt60_schroeder_band(k, &b.band[k]);
    }
    c2b = PROF_STOP();
  }

  printf("alg1: RT60");
  print_rt("", s.rt60_ms, true);
  printf(" s (%s, range %ld dB)\r\n", rt60_method_name(s.method),
         (long)(s.range_q8 / 256));
  printf("alg2:");
  for (uint32_t k = 0; k < RT60_NBANDS; k++) {
    const rt60_band_t *r = &b.band[k];
    print_rt(rt60_band_names[k],
             r->rt60_s < 0.0f ? -1 : (int32_t)(r->rt60_s * 1000.0f + 0.5f),
             r->ok);
  }
  printf("  (? = low confidence)\r\n");
  uint32_t mhz = HAL_RCC_GetSysClockFreq() / 1000000u;
  printf("cycles: alg1 %lu (%lu us), alg2 stft %lu + schroeder %lu = %lu (%lu us)"
         " @ %lu MHz\r\n",
         (unsigned long)c1, (unsigned long)(c1 / mhz), (unsigned long)c2a,
         (unsigned long)c2b, (unsigned long)(c2a + c2b),
         (unsigned long)((c2a + c2b) / mhz), (unsigned long)mhz);

  rating_src_t src;
  int32_t ms = rating_pick_ms(&s, &b, &src);
  printf("rating: %s", rating_name(rating_class(ms)));
  if (ms >= 0) {
    print_rt(" RT60", ms, true);
    printf(" s from %s", src == RATING_SRC_ALG2 ? "alg2" : "alg1");
  }
  printf("\r\n");
  print_quality(&s, &b);
  rating_frame_t bar = rating_bar(ms);
  rating_frame_t bands = rating_bands(&b);
  display_result(&bar, &bands);
}

static void start_measurement(bool force) {
  mic_state_t m = mic_state();
  if (m == MIC_LISTEN || m == MIC_CAPTURE || m == MIC_DONE) {
    printf("busy\r\n");
    return;
  }
  clock_set(clock_idle_mhz()); /* two-clock mode: listen at the low clock */
  if (mic_start(force)) {
    printf(force ? "recording\r\n" : "listening, clap now\r\n");
    display_listen();
  } else {
    printf("busy\r\n");
  }
}

/* key=value so tools/energy_model.py can parse it (--from-p). */
static void print_power(void) {
  power_stats_t p;
  power_get_stats(&p);
  printf("power: total_ms=%lu run_ms=%lu sleep_listen_ms=%lu sleep_idle_ms=%lu"
         " stop2_ms=%lu rtc_wake_us=%lu wakes_rtc=%lu wakes_button=%lu"
         " wakes_uart=%lu\r\n",
         (unsigned long)p.total_ms, (unsigned long)p.run_ms,
         (unsigned long)p.sleep_listen_ms, (unsigned long)p.sleep_idle_ms,
         (unsigned long)p.stop_ms, (unsigned long)p.rtc_wake_us,
         (unsigned long)p.wakes_rtc, (unsigned long)p.wakes_button,
         (unsigned long)p.wakes_uart);
}

/* ---- benchmark (phase 6) ------------------------------------------------- */
#define BENCH_RUNS 20u

enum { B_ALG1, B_STFT, B_SCHR, B_STAGES, B_N = B_STAGES + RT60_PROF_N };

static uint32_t dwt_clock(void) { return DWT->CYCCNT; }

/* Totals come from runs without instrumentation; the stage split from
 * separate instrumented runs (their sum is a bit larger: the timer reads). */
static void bench(void) {
  static uint32_t c[B_N][BENCH_RUNS];
  if (mic_state() != MIC_READY) {
    printf("no capture: record one first (r or f)\r\n");
    return;
  }
  const int16_t *x = mic_buffer();
  rt60_simple_t s;
  rt60_band_t bd;
  clock_set(clock_run_mhz);
  printf("benchmark: %u runs on the last capture...\r\n", BENCH_RUNS);
  for (uint32_t i = 0; i < BENCH_RUNS; i++) {
    rt60_prof_clock = NULL;
    {
      PROF_START();
      rt60_simple(x, CAPTURE_SAMPLES, &s);
      c[B_ALG1][i] = PROF_STOP();
    }
    {
      PROF_START();
      rt60_stft_bands(x, CAPTURE_SAMPLES);
      c[B_STFT][i] = PROF_STOP();
    }
    {
      PROF_START();
      for (uint32_t k = 0; k < RT60_NBANDS; k++) {
        rt60_schroeder_band(k, &bd);
      }
      c[B_SCHR][i] = PROF_STOP();
    }
    rt60_prof_reset();
    rt60_prof_clock = dwt_clock;
    rt60_stft_bands(x, CAPTURE_SAMPLES);
    for (uint32_t k = 0; k < RT60_NBANDS; k++) {
      rt60_schroeder_band(k, &bd);
    }
    rt60_prof_clock = NULL;
    for (uint32_t j = 0; j < RT60_PROF_N; j++) {
      c[B_STAGES + j][i] = rt60_prof_cycles[j];
    }
  }

  static const char *const total_names[B_STAGES] = {"alg1", "alg2 stft+bands",
                                                    "alg2 schroeder+fit"};
  printf("bench: runs=%u sysclk_mhz=%lu wait_states=%lu frames=%lu\r\n",
         BENCH_RUNS, (unsigned long)(HAL_RCC_GetSysClockFreq() / 1000000u),
         (unsigned long)clock_wait_states(),
         (unsigned long)rt60_stft_bands(x, CAPTURE_SAMPLES));
  printf("bench,stage,mean,sd_x10,min,max\r\n");
  for (uint32_t j = 0; j < B_N; j++) {
    uint64_t sum = 0;
    uint32_t mn = UINT32_MAX, mx = 0;
    for (uint32_t i = 0; i < BENCH_RUNS; i++) {
      sum += c[j][i];
      mn = c[j][i] < mn ? c[j][i] : mn;
      mx = c[j][i] > mx ? c[j][i] : mx;
    }
    float mean = (float)sum / BENCH_RUNS;
    float var = 0.0f;
    for (uint32_t i = 0; i < BENCH_RUNS; i++) {
      float d = (float)c[j][i] - mean;
      var += d * d;
    }
    float sd = sqrtf(var / (BENCH_RUNS - 1u));
    printf("bench,%s,%lu,%lu,%lu,%lu\r\n",
           j < B_STAGES ? total_names[j] : rt60_prof_names[j - B_STAGES],
           (unsigned long)(mean + 0.5f), (unsigned long)(sd * 10.0f + 0.5f),
           (unsigned long)mn, (unsigned long)mx);
  }
  printf("bench end\r\n");
  clock_set(clock_idle_mhz());
}

static void dump(void) {
  if (mic_state() != MIC_READY) {
    printf("no capture to dump\r\n");
    return;
  }
  const int16_t *b = mic_buffer();
  uint32_t sum = 0;
  for (uint32_t i = 0; i < CAPTURE_SAMPLES; i++) {
    sum += (uint16_t)b[i];
  }
  printf("DUMP %u %u %lu\r\n", FS_HZ, CAPTURE_SAMPLES, (unsigned long)sum);
  fflush(stdout);
  HAL_UART_Transmit(&huart2, (const uint8_t *)b, CAPTURE_SAMPLES * 2u, 10000);
  printf("\r\nEND\r\n");
}

void app_init(void) {
  setvbuf(stdout, NULL, _IONBF, 0); /* printf goes out at once */
  PROF_INIT();
  __HAL_FLASH_PREFETCH_BUFFER_ENABLE(); /* PREFETCH_ENABLE is 0 in hal_conf */
  display_init();
  power_init();
  app_uart_rx_enable();

  uint32_t sysclk = HAL_RCC_GetSysClockFreq();
  uint32_t div = hdfsdm1_channel3.Init.OutputClock.Divider;
  uint32_t fosr = hdfsdm1_filter0.Init.FilterParam.Oversampling;
  uint32_t iosr = hdfsdm1_filter0.Init.FilterParam.IntOversampling;
  uint32_t pdm = sysclk / div;
  uint32_t fs = pdm / (fosr * iosr);

  printf("\r\nboot ok\r\n");
  printf("SYSCLK = %lu Hz, PDM clock = %lu Hz, fs = %lu Hz (expected %u)\r\n",
         (unsigned long)sysclk, (unsigned long)pdm, (unsigned long)fs,
         FS_HZ);
  if (fs != FS_HZ) {
    printf("WARNING: sample rate mismatch\r\n");
  }
  print_help();
  clock_set(clock_idle_mhz()); /* two-clock mode: idle at the low clock */
  print_info();
}

void app_loop(void) {
  static uint32_t last_toggle;
  static mic_state_t prev = MIC_IDLE;

  /* LED_1 blinks = alive; LED_2 on while the mic is running. */
  if (HAL_GetTick() - last_toggle >= 500u) {
    last_toggle = HAL_GetTick();
    HAL_GPIO_TogglePin(LED_1_GPIO_Port, LED_1_Pin);
  }

  mic_poll();
  mic_state_t s = mic_state();
  HAL_GPIO_WritePin(LED_2_GPIO_Port, LED_2_Pin,
                    (s == MIC_LISTEN || s == MIC_CAPTURE) ? GPIO_PIN_SET
                                                          : GPIO_PIN_RESET);
  if (s != prev) {
    if (s == MIC_CAPTURE) {
      printf("trigger\r\n");
    } else if (s == MIC_READY) {
      print_capture(); /* fs measured at the listening clock */
      clock_set(clock_run_mhz);
      process();
      clock_set(clock_idle_mhz());
    } else if (s == MIC_IDLE && prev == MIC_LISTEN) {
      clock_set(clock_idle_mhz());
      printf("timeout: no clap in 10 s\r\n");
      display_error();
    }
    prev = s;
  }

  display_tick();

  if (btn_up_flag) {
    btn_up_flag = false;
    start_measurement(false);
  }
  if (btn_down_pressed()) {
    display_toggle_view();
  }

  int c = uart_getc();
  switch (c) {
  case 'r':
  case 'f':
    start_measurement(c == 'f');
    break;
  case 'v':
    printf("view: %s\r\n",
           display_toggle_view() == DISPLAY_VIEW_BAR ? "bar" : "bands");
    break;
  case 'd':
    dump();
    break;
  case 'b':
    bench();
    break;
  case 'p':
    print_power();
    break;
  case 'z':
    power_reset_stats();
    printf("power stats reset\r\n");
    break;
  case 'c':
  case 'l': {
    uint32_t mhz = uart_number();
    mic_state_t m = mic_state();
    if (m == MIC_LISTEN || m == MIC_CAPTURE || m == MIC_DONE) {
      printf("busy\r\n");
    } else if (c == 'l' && mhz == 0u) {
      clock_listen_mhz = 0;
    } else if (!clock_supported(mhz)) {
      printf("unsupported clock %lu MHz (80 48 32 24 16 4)\r\n",
             (unsigned long)mhz);
    } else if (c == 'l') {
      clock_listen_mhz = mhz;
    } else {
      clock_run_mhz = mhz;
    }
    clock_set(clock_idle_mhz());
    print_info();
    break;
  }
  case 'i':
    print_info();
    break;
  case 'h':
    print_help();
    break;
  default:
    break;
  }

  /* Sleep until the next interrupt; Stop 2 if nothing is going on. */
  mic_state_t ms = mic_state();
  bool idle = (ms == MIC_IDLE || ms == MIC_READY) && !display_active() &&
              !btn_up_flag;
  bool listening = ms == MIC_LISTEN || ms == MIC_CAPTURE;
  if (power_idle(idle, listening) != POWER_WAKE_NONE) {
    last_toggle = HAL_GetTick(); /* restart the awake blink after a wake */
  }
}
