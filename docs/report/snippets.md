# Snippet candidates (≤ 12 lines each, copied from the code)

Pick one per algorithm; the explanation around them is yours to write.

## Algorithm 1: integer high-pass + 10 ms block energy (`core/src/rt60_simple.c`)

```c
for (uint32_t b = 0; b < nb; b++) {          /* 150 blocks of 160 samples */
  uint64_t e = 0;
  const int16_t *p = &x[b * CORE_BLOCK];
  for (uint32_t i = 0; i < CORE_BLOCK; i++) {
    int32_t v = p[i];
    yq8 += (v - xp) * 256 - (yq8 >> 5);       /* 1st-order high-pass, Q8 */
    xp = v;
    e += (uint64_t)((int64_t)yq8 * yq8);      /* energy, 64-bit MAC */
  }
  db[b] = db10_q8(e);                         /* CLZ + LUT, no float */
}
```

## Algorithm 2: per-frame CMSIS-DSP calls (`core/src/stft_bands.c`, timing macros removed)

```c
for (uint32_t f = 0; f < nf; f++) {           /* 186 frames, hop 128 */
  for (uint32_t i = 0; i < CORE_NFFT; i++) frame[i] = (float)x[f * CORE_HOP + i];
  arm_mult_f32(frame, win, frame, CORE_NFFT);              /* Hann window */
  arm_rfft_fast_f32(&rfft, frame, spec, 0);                /* 256-pt real FFT */
  mag[0] = spec[0] * spec[0];  mag[CORE_NFFT / 2] = spec[1] * spec[1];
  arm_cmplx_mag_squared_f32(&spec[2], &mag[1], CORE_NFFT / 2 - 1);  /* |X|^2 */
  for (uint32_t b = 0; b < RT60_NBANDS; b++) {             /* octave bands */
    float s = 0.0f;
    for (uint32_t k = band_lo[b]; k < band_hi[b]; k++) s += mag[k];
    rt60_band_energy[f][b] = s;
  }
}
```

Alternative for algorithm 2: the Schroeder backward integration + fit in
`core/src/schroeder.c` (the `acc += ...; L[i] = acc + tail;` loop and the `linfit` call).
