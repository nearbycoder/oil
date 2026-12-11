// A deliberately small subset of already compiled jq programs and JSON.
// The input is borrowed. Nothing escapes to stdout until the entire object,
// including every unselected member, has been checked.
#ifndef OIL_JQ_PROJECTION_H
#define OIL_JQ_PROJECTION_H

// Bound the recursive scanner's stack use. libjq handles deeper documents.
enum { OQ_MAX_DEPTH = 64, OQ_PADDING = 16 };

static inline o_bool oq_digit(unsigned char c) { return c >= '0' && c <= '9'; }

static inline o_bool oq_letter(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

// Locate the closing quote. libjq checks the escapes and decodes the string.
static const unsigned char *oq_close_quote(const unsigned char *p) {
    while (*p && *p != '"') {
        if (*p == '\\' && p[1])
            ++p;
        ++p;
    }
    return *p ? p : NULL;
}

// Recognize .identifier, ."literal" and ["literal"] steps only. Decode
// quoted keys in place with libjq. Interpolation isn't a JSON string.
static o_bool oq_projection(char *source, o_bytes *keys) {
    // A filter loaded with -f will usually end with a newline. Keep all
    // whitespace inside quoted keys intact.
    source += strspn(source, " \t\r\n");
    char *end = source + strlen(source);
    while (end != source && strchr(" \t\r\n", end[-1]))
        *--end = 0;
    char *p = source;
    if (*p != '.')
        return 0;
    size_t count = 0;
    while (*p) {
        if (count == OQ_MAX_DEPTH)
            return 0;
        o_bool dot = *p == '.';
        if (dot)
            ++p;
        if (dot && oq_letter(*p)) {
            const char *start = p;
            while (oq_letter(*p) || oq_digit(*p))
                ++p;
            keys[count++] = (o_bytes){(const unsigned char *)start, p - start};
            continue;
        }
        o_bool bracket = *p == '[';
        if (bracket)
            ++p;
        if ((!dot && !bracket) || *p != '"')
            return 0;
        char *start = p;
        const unsigned char *quote = oq_close_quote((const unsigned char *)p + 1);
        if (!quote)
            return 0;
        p = (char *)quote + 1;
        jv key = jv_parse_sized(start, (int)(p - start));
        if (jv_get_kind(key) != JV_KIND_STRING) {
            jv_free(key);
            return 0;
        }
        int n = jv_string_length_bytes(jv_copy(key));
        if (n > p - start) {
            jv_free(key);
            return 0;
        }
        memcpy(start, jv_string_value(key), n);
        jv_free(key);
        keys[count++] = (o_bytes){(const unsigned char *)start, n};
        if (bracket && *p++ != ']')
            return 0;
    }
    keys[count] = (o_bytes){0};
    return count != 0;
}

static inline const unsigned char *oq_space(const unsigned char *p) {
    while (*p == ' ' || *p == '\t' || *p == '\r')
        ++p;
    return p;
}

// Find a closing quote or the first byte requiring special handling.
// The reader pads each block with zeroes, so even a truncated string
// stops within the block. Escapes and invalid UTF-8 go through libjq.
static inline const unsigned char *oq_string_end(const unsigned char *p) {
    for (;;) {
#ifdef __x86_64__
        typedef signed char lane __attribute__((ext_vector_type(16)));
        lane x;
        memcpy(&x, p, sizeof x);
        unsigned mask = __builtin_ia32_pmovmskb128((x < ' ') | (x == '"') | (x == '\\'));
        if (!mask) {
            p += sizeof x;
            continue;
        }
        p += __builtin_ctz(mask);
#else
        while (*p >= ' ' && *p < 0x80 && *p != '"' && *p != '\\')
            ++p;
#endif
        unsigned c = *p;
        if (c == '"' || c == '\\')
            return p;
        if (c < 0xc2 || c > 0xf4)
            return NULL;
        // Reject overlong encodings, surrogates and values above U+10FFFF.
        if ((c == 0xe0 && p[1] < 0xa0) || (c == 0xed && p[1] >= 0xa0) ||
            (c == 0xf0 && p[1] < 0x90) || (c == 0xf4 && p[1] >= 0x90))
            return NULL;
        unsigned width = c < 0xe0 ? 2 : c < 0xf0 ? 3 : 4;
        for (unsigned i = 1; i < width; ++i)
            if ((p[i] & 0xc0) != 0x80)
                return NULL;
        p += width;
    }
}

typedef struct {
    o_bytes text;
    o_bool falsy;
} oq_result;

static const oq_result oq_missing = {O_BYTES("null"), 1};

typedef struct {
    oq_result value;
    jv decoded;
    o_bool raw, nul;
} oq_match;

// Decode one escaped token, including embedded NULs. A key is short-lived,
// but a selected value must remain valid until the rest of the row is checked.
static const unsigned char *oq_escaped(const unsigned char *start, const unsigned char *slash,
                                       jv *out) {
    const unsigned char *quote = oq_close_quote(slash);
    if (!quote)
        return NULL;
    jv s = jv_parse_sized((const char *)start, (int)(quote + 1 - start));
    if (jv_get_kind(s) != JV_KIND_STRING) {
        jv_free(s);
        return NULL;
    }
    *out = s;
    return quote;
}

static o_bytes oq_view(jv value) {
    return (o_bytes){(const unsigned char *)jv_string_value(value),
                     jv_string_length_bytes(jv_copy(value))};
}

static void oq_retain(oq_match *match, jv text) {
    jv_free(match->decoded);
    match->decoded = text;
    match->value = (oq_result){oq_view(text), 0};
}

// Only canonical, exactly representable integers are safe to emit verbatim.
// For other numbers, libjq owns formatting. We can still skip ordinary
// decimal fields after checking their grammar, including the exponent.
static inline const unsigned char *oq_number(const unsigned char *p, oq_match *match) {
    const unsigned char *start = p;
    if (*p == '-')
        ++p;
    if (*p == '0') {
        ++p;
    } else if (*p >= '1' && *p <= '9') {
        do {
            ++p;
        } while (oq_digit(*p));
    } else
        return NULL;
    if (match && p - start <= 15 && !(start[0] == '-' && start[1] == '0') &&
        *p != '.' && *p != 'e' && *p != 'E') {
        match->value = (oq_result){{start, p - start}, 0};
        return p;
    }
    if (*p == '.') {
        if (!oq_digit(*++p))
            return NULL;
        while (oq_digit(*p))
            ++p;
    }
    if (*p == 'e' || *p == 'E') {
        ++p;
        if (*p == '+' || *p == '-')
            ++p;
        const unsigned char *exp = p;
        while (oq_digit(*p))
            ++p;
        if (p == exp || p - exp > 3)
            return NULL;
    }
    if (p - start > 64)
        return NULL;
    if (match) {
        // Keep libjq's exact decimal precision and exponent formatting
        // without parsing the surrounding fields a second time.
        jv number = jv_parse_sized((const char *)start, (int)(p - start));
        if (jv_get_kind(number) != JV_KIND_NUMBER) {
            jv_free(number);
            return NULL;
        }
        oq_retain(match, jv_dump_string(number, 0));
    }
    return p;
}

// 'keys' is NULL outside the selected path. Each recursive call consumes
// one complete object or array, or returns NULL to retry via libjq.
static const unsigned char *oq_container(const unsigned char *p, const o_bytes *keys,
                                         unsigned depth, oq_match *match) {
    if (depth == OQ_MAX_DEPTH)
        return NULL;
    o_bool object = *p == '{';
    unsigned char close = object ? '}' : ']';
    p = oq_space(p + 1);
    if (*p == close)
        return p + 1;
    for (;;) {
        const o_bytes *next = NULL;
        if (object) {
            if (*p != '"')
                return NULL;
            const unsigned char *start = ++p;
            p = oq_string_end(p);
            if (!p)
                return NULL;
            if (*p == '\\') {
                jv key;
                p = oq_escaped(start - 1, p, &key);
                if (!p)
                    return NULL;
                if (keys && o_equal(*keys, oq_view(key)))
                    next = keys + 1;
                jv_free(key);
            } else if (keys && keys->n == (size_t)(p - start) && !memcmp(start, keys->p, keys->n))
                next = keys + 1;
            if (next) {
                // Last occurrence wins, including a replacement parent
                // that no longer contains the requested descendant.
                match->value = oq_missing;
            }
            p = oq_space(p + 1);
            if (*p != ':')
                return NULL;
            p = oq_space(p + 1);
        }
        if (*p == '{' || *p == '[') {
            // libjq formats containers and reports invalid indexing.
            if (next && (!next->p || *p == '['))
                return NULL;
            p = oq_container(p, next, depth + 1, match);
            if (!p)
                return NULL;
        } else if (*p == 'n' && !memcmp(p, "null", 4)) {
            p += 4;
        } else {
            if (next && next->p)
                return NULL;
            if (*p == '"') {
                const unsigned char *start = ++p;
                p = oq_string_end(p);
                if (!p)
                    return NULL;
                if (*p == '\\') {
                    jv text;
                    p = oq_escaped(start - 1, p, &text);
                    if (!p)
                        return NULL;
                    if (next) {
                        oq_retain(match, match->raw ? text : jv_dump_string(text, 0));
                        if (match->nul && memchr(match->value.text.p, 0, match->value.text.n))
                            return NULL; // Let the regular writer apply --raw-output0.
                    } else
                        jv_free(text);
                } else if (next) {
                    // Plain, validated UTF-8 needs no re-encoding. DEL is
                    // valid input but jq escapes it when writing JSON.
                    size_t n = p - start;
                    if (!match->raw && memchr(start, 0x7f, n))
                        return NULL;
                    match->value = (oq_result){match->raw ? (o_bytes){start, n}
                                                         : (o_bytes){start - 1, n + 2}, 0};
                }
                ++p;
            } else if (*p == 't' && !memcmp(p, "true", 4)) {
                p += 4;
                if (next)
                    match->value = (oq_result){O_BYTES("true"), 0};
            } else if (*p == 'f' && !memcmp(p, "false", 5)) {
                p += 5;
                if (next)
                    match->value = (oq_result){O_BYTES("false"), 1};
            } else {
                p = oq_number(p, next ? match : NULL);
                if (!p)
                    return NULL;
            }
        }
        p = oq_space(p);
        if (*p == close)
            return p + 1;
        if (*p != ',')
            return NULL;
        p = oq_space(p + 1);
    }
}
#endif
