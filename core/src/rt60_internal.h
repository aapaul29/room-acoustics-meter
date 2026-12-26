/**
 * @file rt60_internal.h
 * @brief Shared state of algorithm 2 (not part of the public API).
 */
#ifndef RT60_INTERNAL_H_
#define RT60_INTERNAL_H_

#include "rt60.h"
#include "rt60_prof.h"

/* Stage timing, active only when rt60_prof_clock is set (see rt60_prof.h). */
#define RT60_PROF_T0() uint32_t _pt = rt60_prof_clock ? rt60_prof_clock() : 0u
#define RT60_PROF_LAP(stage)                                                   \
  do {                                                                         \
    if (rt60_prof_clock) {                                                     \
      uint32_t _pn = rt60_prof_clock();                                        \
      rt60_prof_cycles[(stage)] += _pn - _pt;                                  \
      _pt = _pn;                                                               \
    }                                                                          \
  } while (0)

/* Band energies of the last rt60_stft_bands call: [frame][band]. */
extern float rt60_band_energy[CORE_MAX_FRAMES][RT60_NBANDS];
extern uint32_t rt60_nframes;

/** Least squares y = a + k t over n points; r = |correlation|. */
void linfit(const float *t, const float *y, uint32_t n, float *k, float *a,
            float *r);

#endif /* RT60_INTERNAL_H_ */
