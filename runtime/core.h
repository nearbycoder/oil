// The freestanding subset is shared by native and wasm32.
typedef unsigned long long o_num;
typedef _Bool o_bool;
typedef int o_unit;
typedef struct {
    const unsigned char *p;
    o_num n;
} o_bytes;
#define O_BYTES(s) ((o_bytes){(const unsigned char *)(s), sizeof(s) - 1})

static inline o_num o_wrap_add(o_num x, o_num y) { return x + y; }
static inline o_num o_wrap_sub(o_num x, o_num y) { return x - y; }
static inline o_num o_wrap_mul(o_num x, o_num y) { return x * y; }
static inline o_num o_sat_add(o_num x, o_num y) { return x + y < x ? ~0ULL : x + y; }
static inline o_num o_sat_sub(o_num x, o_num y) { return x < y ? 0 : x - y; }
static inline o_num o_len(o_bytes b) { return b.n; }
static inline o_num o_at(o_bytes b, o_num i) { return b.p[i]; }
static inline o_num o_byte_or(o_bytes b, o_num i, o_num fallback) {
    return i < b.n ? b.p[i] : fallback;
}
static inline o_bool o_prefix(const unsigned char *p, o_bytes needle) {
    for (o_num j = 0; j < needle.n; j++)
        if (p[j] != needle.p[j])
            return 0;
    return 1;
}
static inline o_bool o_ends_with(o_bytes b, o_bytes suffix) {
    return b.n >= suffix.n && o_prefix(b.p + (b.n - suffix.n), suffix);
}
static inline o_bool o_contains(o_bytes b, o_bytes needle) {
    if (!needle.n)
        return 1;
    if (needle.n > b.n)
        return 0;
    o_num end = b.n - needle.n;
    for (o_num i = 0; i <= end; i++) {
#ifndef __wasm__
        const unsigned char *p = memchr(b.p + i, needle.p[0], end - i + 1);
        if (!p)
            return 0;
        i = p - b.p;
#endif
        if (o_prefix(b.p + i, needle))
            return 1;
    }
    return 0;
}
// Zero-based fields. Missing fields and an empty delimiter produce empty views.
static inline o_bytes o_field(o_bytes b, o_bytes sep, o_num index) {
    if (!sep.n)
        return O_BYTES("");
    o_num start = 0;
    for (o_num i = 0; sep.n <= b.n - i;) {
        if (o_prefix(b.p + i, sep)) {
            if (index == 0)
                return (o_bytes){b.p + start, i - start};
            index--;
            i += sep.n;
            start = i;
        } else
            i++;
    }
    return index ? O_BYTES("") : (o_bytes){b.p + start, b.n - start};
}
static inline o_num o_decimal_or(o_bytes b, o_num fallback) {
    if (!b.n)
        return fallback;
    o_num value = 0;
    for (o_num i = 0; i < b.n; ++i) {
        o_num d = b.p[i] - '0';
        if (d > 9 || value > (~0ULL - d) / 10)
            return fallback;
        value = value * 10 + d;
    }
    return value;
}

typedef struct {
    o_bool ok;
    o_num value;
} o_result;
static inline o_result o_ok(o_num value) { return (o_result){1, value}; }
static inline o_result o_err(o_num code) { return (o_result){0, code}; }

static inline o_result o_checked_add(o_num a, o_num b) {
    return b > ~0ULL - a ? o_err(1) : o_ok(a + b);
}
static inline o_result o_checked_sub(o_num a, o_num b) {
    return b > a ? o_err(1) : o_ok(a - b);
}
static inline o_result o_checked_mul(o_num a, o_num b) {
    return a && b > ~0ULL / a ? o_err(1) : o_ok(a * b);
}
static inline o_result o_checked_div(o_num a, o_num b) {
    return b ? o_ok(a / b) : o_err(2);
}

static inline o_result o_parse_u64(o_bytes input) {
    if (!input.n) return o_err(3);
    o_num value = 0;
    o_bool overflow = 0;
    for (o_num i = 0; i < input.n; ++i) {
        o_num d = input.p[i] - '0';
        if (d > 9) return o_err(3);
        overflow |= value > (~0ULL - d) / 10;
        value = value * 10 + d;
    }
    return overflow ? o_err(1) : o_ok(value);
}

static inline o_result o_checked_at(o_bytes b, o_num i) {
    return i < b.n ? o_ok(b.p[i]) : o_err(4);
}
static inline o_bytes o_take(o_bytes b, o_num n) {
    return (o_bytes){b.p, n < b.n ? n : b.n};
}
static inline o_bytes o_skip(o_bytes b, o_num n) {
    if (n > b.n) n = b.n;
    return (o_bytes){b.p + n, b.n - n};
}
static inline o_bool o_starts_with(o_bytes b, o_bytes prefix) {
    return b.n >= prefix.n && o_prefix(b.p, prefix);
}
static inline o_bool o_equal(o_bytes a, o_bytes b) {
    return a.n == b.n && o_prefix(a.p, b);
}
