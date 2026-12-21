// Only the checked object library can reach this path. Preserve the host's
// sticky flags. Other rounding modes, unmasked traps, DAZ and FTZ must all
// use the pure integer library, just like an unsupported target.
#if defined(__clang__) && defined(__x86_64__) && defined(__SSE2__) && defined(__linux__) && !defined(__FAST_MATH__)
#define O_BINARY32_SSE 1
#define O_BINARY32_RECOVERY __attribute__((noinline,cold))
#include <xmmintrin.h>
#pragma STDC FENV_ACCESS ON
#pragma STDC FP_CONTRACT OFF

static inline int o_binary32_default(unsigned saved) {
    return (saved & ~0x3fu) == 0x1f80u;
}

static inline __m128 o_binary32_input(o_num bits) {
    uint32_t word = bits;
    float x;
    memcpy(&x, &word, sizeof word);
    return _mm_set_ss(x);
}

static inline uint32_t o_binary32_output(__m128 value) {
    uint32_t word;
    float x = _mm_cvtss_f32(value);
    memcpy(&word, &x, sizeof word);
    return word;
}

// One unordered comparison checks both operands without integer moves.
static inline int o_binary32_nan(o_num a, o_num b) {
    return __builtin_isunordered(_mm_cvtss_f32(o_binary32_input(a)),
                                 _mm_cvtss_f32(o_binary32_input(b)));
}
#else
#define O_BINARY32_RECOVERY
#endif
