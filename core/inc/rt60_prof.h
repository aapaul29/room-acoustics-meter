/**
 * @file rt60_prof.h
 * @brief Optional cycle accounting inside algorithm 2 (off by default).
 *
 * Set rt60_prof_clock to a free-running cycle counter (the DWT on the board)
 * and the STFT and line-fit stages add their cycles to rt60_prof_cycles.
 * With rt60_prof_clock == NULL (the default, and on the host) nothing is
 * measured and the cost is one pointer test per frame.
 */
#ifndef RT60_PROF_H_
#define RT60_PROF_H_

#include <stdint.h>

typedef enum {
  RT60_PROF_CONVERT = 0, /* int16 -> float frame copy (+ loop overhead) */
  RT60_PROF_WINDOW,      /* arm_mult_f32, Hann window */
  RT60_PROF_FFT,         /* arm_rfft_fast_f32, 256 points */
  RT60_PROF_MAG,         /* |X|^2, arm_cmplx_mag_squared_f32 */
  RT60_PROF_BANDS,       /* octave-band sums */
  RT60_PROF_FIT,         /* linfit (least squares), all calls */
  RT60_PROF_N
} rt60_prof_stage_t;

extern const char *const rt60_prof_names[RT60_PROF_N];
extern uint32_t (*rt60_prof_clock)(void);
extern uint32_t rt60_prof_cycles[RT60_PROF_N];

void rt60_prof_reset(void);

#endif /* RT60_PROF_H_ */
