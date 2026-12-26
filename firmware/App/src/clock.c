/**
 * @file clock.c
 * @brief Runtime SYSCLK switching (see clock.h).
 */
#include "clock.h"

#include "main.h"
#include "power.h"

extern DFSDM_Channel_HandleTypeDef hdfsdm1_channel3;
extern UART_HandleTypeDef huart2;
void SystemClock_Config(void); /* main.c */

uint32_t clock_run_mhz = CLOCK_DEFAULT_RUN_MHZ;
uint32_t clock_listen_mhz = CLOCK_DEFAULT_LISTEN_MHZ;

/* PLL from MSI 4 MHz, M = 1: f = 4 MHz * N / R, VCO = 4 * N in 64..344 MHz */
typedef struct {
  uint8_t mhz, n, r;
} pll_t;
static const pll_t plls[] = {
    {80, 40, 2}, {48, 24, 2}, {32, 16, 2}, {24, 24, 4}, {16, 16, 4},
};
#define MSI_MHZ 4u


/* Range 1 wait states: <=16 MHz 0, <=32 1, <=48 2, <=64 3, <=80 4 */
static uint32_t latency(uint32_t mhz) {
  return mhz <= 16u ? FLASH_LATENCY_0
         : mhz <= 32u ? FLASH_LATENCY_1
         : mhz <= 48u ? FLASH_LATENCY_2
         : mhz <= 64u ? FLASH_LATENCY_3
                      : FLASH_LATENCY_4;
}

bool clock_supported(uint32_t mhz) {
  if (mhz == MSI_MHZ) return true;
  for (uint32_t i = 0; i < sizeof plls / sizeof plls[0]; i++) {
    if (plls[i].mhz == mhz) return true;
  }
  return false;
}

uint32_t clock_idle_mhz(void) {
  return clock_listen_mhz ? clock_listen_mhz : clock_run_mhz;
}

uint32_t clock_mhz(void) { return HAL_RCC_GetSysClockFreq() / 1000000u; }

uint32_t clock_wait_states(void) {
  return (FLASH->ACR & FLASH_ACR_LATENCY) >> FLASH_ACR_LATENCY_Pos;
}

/* PDM clock (DFSDM CKOUT) off. Done before any SYSCLK change: with the old
 * divider the mic would briefly get e.g. 80/8 = 10 MHz (spec max ~3 MHz)
 * and could stay silent for many seconds afterwards. */
void clock_pdm_off(void) {
  DFSDM1_Channel0->CHCFGR1 &= ~DFSDM_CHCFGR1_DFSDMEN;
}

/* DFSDM output clock divider lives in channel 0 and may only change with the
 * DFSDM disabled (the filters are stopped whenever the mic is idle). */
static void set_pdm_divider(uint32_t div) {
  clock_pdm_off();
  MODIFY_REG(DFSDM1_Channel0->CHCFGR1, DFSDM_CHCFGR1_CKOUTDIV,
             (div - 1u) << DFSDM_CHCFGR1_CKOUTDIV_Pos);
  DFSDM1_Channel0->CHCFGR1 |= DFSDM_CHCFGR1_DFSDMEN;
  hdfsdm1_channel3.Init.OutputClock.Divider = div;
}

bool clock_set(uint32_t mhz) {
  if (!clock_supported(mhz)) {
    return false;
  }
  if (mhz == clock_mhz()) {
    return true;
  }
  power_uart_flush();
  clock_pdm_off(); /* back on with the new divider below */

  RCC_ClkInitTypeDef clk = {0};
  clk.ClockType = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK |
                  RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
  clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
  clk.APB1CLKDivider = RCC_HCLK_DIV1;
  clk.APB2CLKDivider = RCC_HCLK_DIV1;

  /* 1. run from MSI 4 MHz so the PLL can be changed */
  clk.SYSCLKSource = RCC_SYSCLKSOURCE_MSI;
  if (HAL_RCC_ClockConfig(&clk, latency(MSI_MHZ)) != HAL_OK) {
    return false;
  }
  __HAL_RCC_PLL_DISABLE();
  while (__HAL_RCC_GET_FLAG(RCC_FLAG_PLLRDY)) {
  }

  /* 2. new PLL and switch to it */
  if (mhz != MSI_MHZ) {
    const pll_t *p = plls;
    while (p->mhz != mhz) p++;
    /* Registers, not HAL_RCC_OscConfig: HAL refuses any main-PLL change while
     * PLLSAI1 (ADC clock, enabled by the ADC MSP init) is on, because the two
     * share source and M. Only N and R change here; source MSI and M = 1 stay
     * as SystemClock_Config() set them. */
    MODIFY_REG(RCC->PLLCFGR, RCC_PLLCFGR_PLLN | RCC_PLLCFGR_PLLR,
               ((uint32_t)p->n << RCC_PLLCFGR_PLLN_Pos) |
                   ((uint32_t)(p->r / 2u - 1u) << RCC_PLLCFGR_PLLR_Pos));
    SET_BIT(RCC->CR, RCC_CR_PLLON);
    SET_BIT(RCC->PLLCFGR, RCC_PLLCFGR_PLLREN);
    uint32_t t0 = HAL_GetTick();
    bool locked = true;
    while (!__HAL_RCC_GET_FLAG(RCC_FLAG_PLLRDY)) {
      if (HAL_GetTick() - t0 > 5u) {
        locked = false;
        break;
      }
    }
    if (!locked) {
      SystemClock_Config(); /* back to the known 80 MHz setup */
      mhz = 80u;
    } else {
      clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
      if (HAL_RCC_ClockConfig(&clk, latency(mhz)) != HAL_OK) {
        SystemClock_Config();
        mhz = 80u;
      }
    }
  }

  /* 3. peripherals that depend on the clock (SysTick is redone by HAL) */
  set_pdm_divider(mhz / 2u); /* 2 MHz PDM */
  power_pdm_restarted(); /* PDM clock was off/slow during the switch */
  huart2.Init.OverSampling =
      mhz < 16u ? UART_OVERSAMPLING_8 : UART_OVERSAMPLING_16; /* BRR >= 16 */
  HAL_UART_Init(&huart2);
  SET_BIT(huart2.Instance->CR1, USART_CR1_RXNEIE); /* app.c RX interrupt */
  return true;
}

void clock_after_wake(void) {
  /* SystemClock_Config() put SYSCLK back to 80 MHz; the DFSDM divider and
   * the UART may still be set for another clock. */
  uint32_t want = clock_idle_mhz();
  huart2.Init.OverSampling = UART_OVERSAMPLING_16;
  HAL_UART_Init(&huart2);
  SET_BIT(huart2.Instance->CR1, USART_CR1_RXNEIE); /* app.c RX interrupt */
  if (want != 80u) {
    clock_set(want); /* PDM clock stays off until its divider fits */
  } else {
    set_pdm_divider(40u);
  }
  power_pdm_restarted();
}
