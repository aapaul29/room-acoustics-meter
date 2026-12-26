/**
 * @file rt60_prof.c
 * @brief Optional stage cycle accounting (see rt60_prof.h).
 */
#include "rt60_prof.h"

const char *const rt60_prof_names[RT60_PROF_N] = {
    "convert", "window", "fft", "magnitude", "band sums", "fit"};

uint32_t (*rt60_prof_clock)(void);
uint32_t rt60_prof_cycles[RT60_PROF_N];

void rt60_prof_reset(void) {
  for (uint32_t i = 0; i < RT60_PROF_N; i++) {
    rt60_prof_cycles[i] = 0;
  }
}
