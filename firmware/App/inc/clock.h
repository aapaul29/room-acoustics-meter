/**
 * @file clock.h
 * @brief Runtime SYSCLK switching (frequency sweep and two-clock listening).
 *
 * Supported: 80, 48, 32, 24, 16 MHz (PLL from MSI 4 MHz) and 4 MHz (MSI, no
 * PLL). Each switch also sets the flash wait states, keeps the PDM clock at
 * 2 MHz (DFSDM divider = MHz / 2, so fs stays 16 kHz) and recomputes the
 * USART2 baud rate. Voltage range 1 throughout. Only call it while the mic is
 * stopped.
 *
 * Two-clock mode: everything except the computation (listening, recording,
 * idling awake, UART) runs at clock_listen_mhz (default 16 MHz); only the
 * algorithms and the benchmark run at clock_run_mhz (80 MHz). Listening and
 * waiting dominate the energy and scale with f, processing does not.
 * clock_listen_mhz = 0: one clock (clock_run_mhz) for everything.
 */
#ifndef CLOCK_H_
#define CLOCK_H_

#include <stdbool.h>
#include <stdint.h>

#define CLOCK_DEFAULT_RUN_MHZ    80u
#define CLOCK_DEFAULT_LISTEN_MHZ 16u

extern uint32_t clock_run_mhz;    /* processing clock */
extern uint32_t clock_listen_mhz; /* everything else; 0 = clock_run_mhz */

/** Clock for everything but processing. */
uint32_t clock_idle_mhz(void);

bool clock_supported(uint32_t mhz);
/** Switch SYSCLK. Returns false (and changes nothing) if unsupported. */
bool clock_set(uint32_t mhz);
uint32_t clock_mhz(void);
/** Flash wait states for the current clock (for the sweep table). */
uint32_t clock_wait_states(void);
/** After Stop 2 (SystemClock_Config = 80 MHz): back to clock_idle_mhz(). */
void clock_after_wake(void);
/** Stop the PDM mic clock (before Stop 2 or a clock change). */
void clock_pdm_off(void);

#endif /* CLOCK_H_ */
