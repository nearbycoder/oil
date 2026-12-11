// fd accepts Rust regular expressions. Translate the common dialect into
// PCRE2 without enabling lookaround, recursive calls, backreferences or
// control verbs simply because the engine would accept them.
static int ofd_hex(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

static const char *ofd_codepoint(const char *p, unsigned *value) {
    unsigned digits = *p == 'x' ? 2 : *p == 'u' ? 4 : 8;
    o_bool braces = *++p == '{';
    p += braces;
    *value = 0;
    const char *start = p;
    while (braces || digits) {
        int c = ofd_hex(*p);
        if (c < 0)
            break;
        *value = 16 * *value + c;
        if (*value > 0x10ffff)
            return NULL;
        p++;
        if (!braces)
            digits--;
    }
    if (start == p || (braces ? *p != '}' : digits != 0) || (*value >= 0xd800 && *value <= 0xdfff))
        return NULL;
    return p + braces;
}

static char *ofd_flags(const char **pos, char *out) {
    const char *p = *pos;
    if (*p == ':') {
        *pos = p + 1;
        return stpcpy(out, "(?:");
    }
    if (*p == '<' || (*p == 'P' && p[1] == '<')) {
        const char *name = p + 1 + (*p == 'P');
        const char *end = strchr(name, '>');
        if (!end || end == name || *name == '!' || *name == '=')
            return NULL;
        out = stpcpy(out, "(?<");
        memcpy(out, name, end - name + 1);
        *pos = end + 1;
        return out + (end - name + 1);
    }
    // Rust's u flag enables Unicode. In PCRE2, a enables ASCII classes,
    // so it belongs on the opposite side of the minus sign.
    unsigned set = 0, clear = 0;
    const char *keys = "imsUxRu";
    o_bool minus = 0;
    while (*p && *p != ':' && *p != ')') {
        if (*p == '-' && !minus) {
            minus = 1;
            p++;
            continue;
        }
        const char *key = strchr(keys, *p++);
        if (!key)
            return NULL;
        unsigned bit = 1u << (key - keys);
        if ((set | clear) & bit)
            return NULL;
        if (minus)
            clear |= bit;
        else
            set |= bit;
    }
    if (!*p || !(set | clear) || (minus && !clear))
        return NULL;
    out = stpcpy(out, "(?");
    for (unsigned i = 0; i < 5; i++)
        if (set & (1u << i))
            *out++ = keys[i];
    enum { COMMON = (1u << 5) - 1, UNICODE = 1u << 6 };
#ifdef PCRE2_EXTRA_ASCII_BSW
    if (clear & UNICODE)
        *out++ = 'a';
    o_bool enable_unicode = set & UNICODE;
#else
    o_bool enable_unicode = 0;
#endif
    if ((clear & COMMON) || enable_unicode) {
        *out++ = '-';
        for (unsigned i = 0; i < 5; i++)
            if (clear & (1u << i))
                *out++ = keys[i];
        if (enable_unicode)
            out = stpcpy(out, "aDaSaW");
    }
    // R is a line-ending option in Rust. Never forward (?R), which
    // would mean a recursive expression in PCRE2.
    *out++ = *p;
    *pos = p + 1;
    return out;
}

// PCRE2 recognizes most script names directly, but requires the short
// Unicode general-category codes for the long spellings below.
static const char *ofd_category(const char *s, size_t n) {
    static const struct { const char *name, *code; } names[] = {
        {"Letter", "L"}, {"Lowercase_Letter", "Ll"}, {"Uppercase_Letter", "Lu"},
        {"Titlecase_Letter", "Lt"}, {"Modifier_Letter", "Lm"}, {"Other_Letter", "Lo"},
        {"Number", "N"}, {"Digit", "Nd"}, {"Decimal_Number", "Nd"}, {"Letter_Number", "Nl"},
        {"Other_Number", "No"}, {"Punctuation", "P"}, {"Symbol", "S"},
        {"Separator", "Z"}, {"Mark", "M"}, {"Control", "Cc"}, {"Other", "C"},
        {"Space_Separator", "Zs"}, {"Nonspacing_Mark", "Mn"}, {"Currency_Symbol", "Sc"},
    };
    for (size_t i = 0; i < sizeof names / sizeof *names; ++i)
        if (strlen(names[i].name) == n && !strncasecmp(s, names[i].name, n))
            return names[i].code;
    return NULL;
}

// Translating POSIX classes to explicit ranges preserves Unicode folding
// of ASCII endpoints, including long s and the Kelvin sign under -i.
static const char *ofd_posix_ranges(const char **pos) {
    static const struct { const char *token, *ranges; } classes[] = {
        {"alnum:]", "0-9A-Za-z"}, {"alpha:]", "A-Za-z"}, {"ascii:]", "\\x00-\\x7f"},
        {"blank:]", "\\x09\\x20"}, {"cntrl:]", "\\x00-\\x1f\\x7f"}, {"digit:]", "0-9"},
        {"graph:]", "\\x21-\\x7e"}, {"lower:]", "a-z"}, {"print:]", "\\x20-\\x7e"},
        {"punct:]", "\\x21-\\x2f\\x3a-\\x40\\x5b-\\x60\\x7b-\\x7e"},
        {"space:]", "\\x09-\\x0d\\x20"}, {"upper:]", "A-Z"},
        {"word:]", "0-9A-Z_a-z"}, {"xdigit:]", "0-9A-Fa-f"},
    };
    for (size_t i = 0; i < sizeof classes / sizeof *classes; i++) {
        size_t n = strlen(classes[i].token);
        if (!strncmp(*pos, classes[i].token, n)) {
            *pos += n;
            return classes[i].ranges;
        }
    }
    return NULL;
}

static pcre2_code *ofd_compile_regex(const char *s, uint32_t flags) {
    size_t n = strlen(s);
    if (n > (PTRDIFF_MAX - 16) / 12)
        o_fail("pattern too long");
    char *expr = o_resize(NULL, n * 12 + 16);
    char *out = expr;
    if (!strncmp(s, "(?", 2) && s[2 + strspn(s + 2, "imsUxu")] == 'R')
        out = stpcpy(out, "(*ANYCRLF)");
    unsigned level = 0;
    // A whole-pattern opt-out can match arbitrary filename bytes. A
    // scoped opt-out in a Unicode pattern still uses ASCII character types.
    o_bool bytes = !strncmp(s, "(?-u)", 5) ||
                   (!strncmp(s, "(?-u:", 5) && strchr(s + 5, ')') == s + n - 1);
    for (const char *p = s; *p;) {
        char c = *p++;
        if (c == '\\') {
            char escape = *p;
            if (!escape || ofd_digit(escape))
                goto invalid;
            if (escape == 'x' || escape == 'u' || escape == 'U') {
                unsigned value;
                p = ofd_codepoint(p, &value);
                if (!p)
                    goto invalid;
                out += sprintf(out, "\\x{%x}", value);
                continue;
            }
            if (escape == 'v') {
                out = stpcpy(out, "\\x0b");
                p++;
                continue;
            }
            if (level && strchr("ABbz", escape))
                goto invalid;
            if (escape == 'b' && p[1] == '{' && !ofd_digit(p[2])) {
                if (!strncmp(p, "b{start}", 8)) {
                    out = stpcpy(out, "(?<!\\w)(?=\\w)");
                    p += 8;
                } else if (!strncmp(p, "b{end}", 6)) {
                    out = stpcpy(out, "(?<=\\w)(?!\\w)");
                    p += 6;
                } else if (!strncmp(p, "b{start-half}", 13)) {
                    out = stpcpy(out, "(?<!\\w)");
                    p += 13;
                } else if (!strncmp(p, "b{end-half}", 11)) {
                    out = stpcpy(out, "(?!\\w)");
                    p += 11;
                } else
                    goto invalid;
                continue;
            }
            if (!level && (escape == '<' || escape == '>')) {
                out = stpcpy(out, escape == '<' ? "(?<!\\w)(?=\\w)" : "(?<=\\w)(?!\\w)");
                p++;
                continue;
            }
            if (((escape >= 'a' && escape <= 'z') || (escape >= 'A' && escape <= 'Z')) &&
                !strchr("ABDSWabdfnrstzwpP", escape))
                goto invalid;
            if (escape == 'p' || escape == 'P') {
                if (bytes)
                    goto invalid;
                if (p[1] == '{') {
                    const char *end = strchr(p + 2, '}');
                    if (!end)
                        goto invalid;
                    const char *code = ofd_category(p + 2, end - p - 2);
                    // In caseless matching PCRE2 folds Lu and Ll, but it
                    // leaves binary Uppercase and Lowercase properties alone.
                    if ((flags & PCRE2_CASELESS) && end - p == 11 &&
                        (!strncasecmp(p + 2, "Uppercase", 9) ||
                         !strncasecmp(p + 2, "Lowercase", 9))) {
                        out += sprintf(out, "[%s\\p{%.*s}\\p{Lu}]", escape == 'P' ? "^" : "",
                                       9, p + 2);
                        p = end + 1;
                        continue;
                    }
                    if (code) {
                        out += sprintf(out, "\\%c{%s}", escape, code);
                        p = end + 1;
                        continue;
                    }
                }
            }
            *out++ = c;
            *out++ = *p++;
        } else if (c == '[') {
            if (level && *p == ':') {
                o_bool negative = p[1] == '^';
                const char *end = p + 1 + negative;
                const char *ranges = ofd_posix_ranges(&end);
                if (ranges) {
#ifdef PCRE2_ALT_EXTENDED_CLASS
                    out += sprintf(out, "[%s%s]", negative ? "^" : "", ranges);
#else
                    // Older PCRE2 cannot express a nested inverted set.
                    if (negative)
                        goto invalid;
                    out = stpcpy(out, ranges);
#endif
                    p = end;
                    continue;
                }
            }
            level++;
            *out++ = c;
        } else if (c == ']' && level) {
            level--;
            *out++ = c;
        } else if (c == '(' && !level && *p == '*')
            goto invalid;
        else if (c == '(' && !level && *p == '?') {
            p++;
            out = ofd_flags(&p, out);
            if (!out)
                goto invalid;
        } else
            *out++ = c;
    }
    *out = 0;
    // A filename is one subject even when it contains line breaks.
    flags |= PCRE2_DOLLAR_ENDONLY | PCRE2_DOTALL;
#ifdef PCRE2_ALT_EXTENDED_CLASS
    flags |= PCRE2_ALT_EXTENDED_CLASS;
#endif
    if (!bytes)
        flags |= PCRE2_UTF | PCRE2_MATCH_INVALID_UTF | PCRE2_UCP;
    pcre2_code *code = ofd_compile(expr, flags, 1);
    free(expr);
    return code;
invalid:
    free(expr);
    ofd_error(1, "unsupported regular expression");
    return NULL;
}

// Rust smart case examines the endpoints of the resulting ranges, not
// the letters inside a negated class. Resolve simple ASCII classes here.
static const char *ofd_ascii_class(const char *p, o_bool glob, o_bool *upper) {
    o_bool negated = *p == '^' || (glob && *p == '!');
    p += negated;
    unsigned char selected[128];
    memset(selected, negated, sizeof selected);
    while (*p && *p != ']') {
        unsigned char a = *p++, b = a;
        if (a >= 128 || a == '[' || a == '\\')
            return NULL;
        if (*p == '-' && p[1] && p[1] != ']') {
            b = p[1];
            if (b >= 128 || b == '[' || b == '\\' || b < a)
                return NULL;
            p += 2;
        }
        memset(selected + a, !negated, b - a + 1);
    }
    if (!*p)
        return NULL;
    *upper = 0;
    for (unsigned i = 'A'; i <= 'Z'; i++)
        if (selected[i] && (!selected[i - 1] || !selected[i + 1]))
            *upper = 1;
    return p + 1;
}

// Use the same Unicode uppercase predicate for escaped and direct literals.
static o_bool ofd_upper_codepoint(pcre2_code *upper, unsigned value) {
    if (value < 128)
        return value >= 'A' && value <= 'Z';
    unsigned count = value < 0x800 ? 1 : value < 0x10000 ? 2 : 3;
    char text[5] = {0};
    for (unsigned i = count; i; i--) {
        text[i] = 0x80 | (value & 63);
        value >>= 6;
    }
    text[0] = (count == 1 ? 0xc0 : count == 2 ? 0xe0 : 0xf0) | value;
    return ofd_matches(upper, text);
}

static o_bool ofd_smart_case(pcre2_code *upper, const char *s) {
    if (ofd.exact || ofd.fixed)
        return ofd_matches(upper, s);
    char *text = ofd_join("", s), *out = text;
    for (const char *p = s; *p;) {
        char c = *p++;
        if (c == '[') {
            if (!ofd.glob && (!strncmp(p, ":upper:]", 8) || !strncmp(p, ":alpha:]", 8) ||
                              !strncmp(p, ":alnum:]", 8) || !strncmp(p, ":word:]", 7) ||
                              !strncmp(p, ":xdigit:]", 9))) {
                *out++ = 'A';
                p = strchr(p, ']') + 1;
                continue;
            }
            o_bool uppercase;
            const char *end = ofd_ascii_class(p, ofd.glob, &uppercase);
            if (end) {
                if (uppercase)
                    *out++ = 'A';
                p = end;
                continue;
            }
        } else if (c == '\\' && *p) {
            if (ofd.glob) {
                *out++ = *p++;
                continue;
            }
            if (strchr("xuU", *p)) {
                unsigned value;
                const char *end = ofd_codepoint(p, &value);
                if (end) {
                    if (ofd_upper_codepoint(upper, value))
                        *out++ = 'A';
                    p = end;
                    continue;
                }
            }
            if (*p == 'w' || *p == 'W')
                *out++ = 'A';
            if ((*p == 'p' || *p == 'P') && p[1] == '{') {
                const char *end = strchr(p + 2, '}');
                if (end) {
                    size_t n = end - p - 2;
                    const char *name = ofd_category(p + 2, n);
                    if (name || n <= 2) {
                        if (!name)
                            name = p + 2;
                        if (name[0] == 'L' && name[1] != 'l')
                            *out++ = 'A';
                    } else if (strncasecmp(p + 2, "Lowercase}", 10) &&
                               strncasecmp(p + 2, "ASCII}", 6) &&
                               strncasecmp(p + 2, "White_Space}", 12) &&
                               strncasecmp(p + 2, "Space}", 6)) {
                        *out++ = 'A';
                    }
                    p = end + 1;
                    continue;
                }
            }
            p++;
            continue;
        } else if (!ofd.glob && c == '(' && *p == '?') {
            p++;
            if (!strncmp(p, "P<", 2) || *p == '<')
                p += strcspn(p, ">");
            else
                p += strspn(p, "imsUxRu-");
            continue;
        }
        *out++ = c;
    }
    *out = 0;
    o_bool result = ofd_matches(upper, text);
    free(text);
    return result;
}
