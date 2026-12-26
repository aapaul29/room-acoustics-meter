/**
 * @file power.h
 * @brief Low-power modes: Sleep (WFI) while awake, Stop 2 when idle.
 *
 * DFSDM stops in Stop mode, so listening/capturing only uses Sleep: the CPU
 * waits in WFI and wakes on each DMA half-transfer (10 ms) and SysTick (1 ms).
 * When the application is idle and the UART has been quiet for
 * POWER_AWAKE_MS, the MCU enters Stop 2. Wake-up sources:
 *   - BTN_UP (PC13 EXTI)            -> application starts a measurement
 *   - RTC wake-up timer, every 5 s  -> short LED_1 flash, back to Stop 2
 *   - falling edge on USART2 RX (PA3, EXTI3) -> stay awake POWER_AWAKE_MS.
 *     The byte that woke the MCU is lost, so a host sends a wake byte first.
 * HAL_GetTick() is advanced by the time spent in Stop 2 (read from the RTC).
 */
#ifndef POWER_H_
#define POWER_H_

#include <stdbool.h>
#include <stdint.h>

#define POWER_AWAKE_MS   30000u /* stay awake after the last UART byte */
#define POWER_RTC_WAKE_S 5u     /* RTC wake-up period in Stop 2 */
#define POWER_FLASH_MS   5u     /* LED_1 alive flash on each RTC wake (in Sleep) */

typedef enum {
  POWER_WAKE_NONE = 0,
  POWER_WAKE_RTC,
  POWER_WAKE_BUTTON,
  POWER_WAKE_UART,
} power_wake_t;

/* Time per mode since boot or the last power_reset_stats(). Run = awake
 * minus the time in WFI. ISRs that run during WFI (DMA blocks, SysTick) count
 * as Sleep; they take well under 1 % of the time. */
typedef struct {
  uint32_t total_ms;
  uint32_t run_ms;          /* CPU active at SYSCLK */
  uint32_t sleep_listen_ms; /* WFI with the mic (DFSDM + DMA) running */
  uint32_t sleep_idle_ms;   /* WFI, mic off (display, UART awake window) */
  uint32_t stop_ms;         /* Stop 2 */
  uint32_t rtc_wake_us;     /* awake per RTC wake, average */
  uint32_t wakes_rtc, wakes_button, wakes_uart;
} power_stats_t;

void power_init(void);
/** Call on every received UART byte: keeps the MCU out of Stop 2 a while. */
void power_activity(void);
/**
 * End of each main-loop pass. may_stop = application is idle (no
 * measurement, display off). Either waits in Sleep (WFI) until the next
 * interrupt or, when allowed, enters Stop 2 and returns after the wake-up.
 */
power_wake_t power_idle(bool may_stop, bool listening);
void power_get_stats(power_stats_t *s);
void power_reset_stats(void);
/** ms since the PDM mic clock restarted (boot or Stop 2 exit). The mic
 * output drifts for a few seconds after that (see MIC_SETTLE_MS in mic.c). */
uint32_t power_pdm_on_ms(void);
/** The PDM clock was stopped or changed (clock switch): mic restarts. */
void power_pdm_restarted(void);
/** Last thing printed before Stop 2 must have left the UART. */
void power_uart_flush(void);

#endif /* POWER_H_ */
