// Host-side pattern matching. The Oil caller owns CLI parsing and file selection.
// Each option is copied, so a borrowed Oil slice never outlives its owner.
#pragma once
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#include <time.h>
#ifdef __x86_64__
#include <immintrin.h>
#endif

typedef struct {
    unsigned char *text;
    size_t size;
    pcre2_code *code;
    pcre2_match_data *match;
    unsigned captures;
    size_t capture_base;
} og_pattern;

typedef enum { OG_LINES, OG_COUNT, OG_OCCURRENCES, OG_FILES, OG_WITHOUT, OG_JSON } og_mode;
typedef enum { OG_AUTO, OG_RAW, OG_UTF8, OG_UTF16LE, OG_UTF16BE, OG_1252, OG_USER_DEFINED } og_encoding;

typedef struct {
    o_num elapsed, searches, hits, searched, printed, lines, matches;
} og_stats;
static o_num og_time_ns(void);

static struct {
    og_stats file, total;
    o_num start;
    og_pattern *patterns;
    og_pattern grapheme;
    size_t length;
    int casing; // 0 sensitive, 1 insensitive, 2 smart
    o_bool fixed, word, full, invert, bytes, no_messages;
    og_mode mode;
    og_encoding encoding;
    o_bool only, column, hide_number, heading, vimgrep, printed;
    char *replacement;
    o_bytes group_sep, context_sep, match_sep;
    o_bool trim, preview, multiline, dotall, pcre, automatic, search_binary, stream_counts;
    o_num columns;
    o_num before, after;
    o_bool passthru, no_separator, text, stop;
    o_num max;
    o_bool limited, quiet, include_zero, filename, number, offset, nul, null_data, crlf;
    o_bool initialized, failed, hit, pattern_given;
} og;

static o_num og_error(const char *msg) {
    og.failed = 1;
    if (!og.no_messages)
        fprintf(stderr, "ogrep: %s\n", msg);
    return 2;
}

static char *og_copy(o_bytes b) {
    if (b.n >= PTRDIFF_MAX)
        return NULL;
    char *s = malloc(b.n + 1);
    if (s) {
        if (b.n)
            memcpy(s, b.p, b.n);
        s[b.n] = 0;
    }
    return s;
}

static o_num og_add(o_bytes pattern) {
    if (og.length >= PTRDIFF_MAX / sizeof(og_pattern))
        return og_error("too many patterns");
    og_pattern *p = realloc(og.patterns, (og.length + 1) * sizeof(*p));
    if (!p)
        return og_error("allocation failed");
    og.patterns = p;
    p[og.length] = (og_pattern){.text = (unsigned char *)og_copy(pattern), .size = pattern.n};
    if (!p[og.length].text)
        return og_error("allocation failed");
    og.pattern_given = 1;
    og.length++;
    return 0;
}

static FILE *og_open(o_bytes path) {
    if (o_equal(path, O_BYTES("-")))
        return stdin;
    if (memchr(path.p, 0, path.n)) {
        og_error("NUL in file name");
        return NULL;
    }
    char *s = og_copy(path);
    if (!s) {
        og_error("allocation failed");
        return NULL;
    }
    FILE *input = fopen(s, "rb");
    if (!input) {
        if (!og.no_messages)
            fprintf(stderr, "ogrep: %s: %s\n", s, strerror(errno));
        og.failed = 1;
    }
    free(s);
    return input;
}

static o_num og_patterns_from(o_bytes path) {
    FILE *f = og_open(path);
    if (!f)
        return 2;
    og.pattern_given = 1;
    size_t cap = 0;
    char *line = NULL;
    ssize_t n;
    while ((n = getline(&line, &cap, f)) >= 0) {
        if (n && line[n - 1] == '\n')
            n--;
        if (n && line[n - 1] == '\r')
            n--;
        if (og_add((o_bytes){(unsigned char *)line, n}))
            break;
    }
    if (!feof(f) && !og.failed)
        og_error("cannot read pattern file");
    free(line);
    if (f != stdin)
        fclose(f);
    return og.failed ? 2 : 0;
}

static int og_hex(unsigned char ch) {
    if (ch >= '0' && ch <= '9')
        return ch - '0';
    if (ch >= 'A' && ch <= 'F')
        return ch - 'A' + 10;
    if (ch >= 'a' && ch <= 'f')
        return ch - 'a' + 10;
    return -1;
}

// Separators may contain arbitrary bytes, including an escaped NUL.
static o_num og_separator(o_bytes *dest, o_bytes value) {
    unsigned char *s = (unsigned char *)og_copy(value);
    if (!s)
        return og_error("allocation failed");
    size_t end = 0;
    for (size_t i = 0; i < value.n; ++i) {
        if (s[i] == '\\' && i + 1 < value.n) {
            unsigned char c = s[i + 1];
            if (c == 't' || c == 'n' || c == 'r' || c == '0' || c == '\\') {
                s[end++] = c == 't'   ? '\t'
                           : c == 'n' ? '\n'
                           : c == 'r' ? '\r'
                           : c == '0' ? 0
                                      : '\\';
                i++;
                continue;
            }
            if (c == 'x' && i + 3 < value.n && og_hex(s[i + 2]) >= 0 && og_hex(s[i + 3]) >= 0) {
                s[end++] = og_hex(s[i + 2]) * 16 + og_hex(s[i + 3]);
                i += 3;
                continue;
            }
        }
        s[end++] = s[i];
    }
    free((void *)dest->p);
    *dest = (o_bytes){s, end};
    return 0;
}

// Encoding is selected per file. Detection strips only a leading BOM.
// --encoding=none bypasses detection, while --no-encoding restores auto.
static o_num og_encoding_option(o_bytes value) {
    if (o_equal(value, O_BYTES("auto")))
        og.encoding = OG_AUTO;
    else if (o_equal(value, O_BYTES("none")))
        og.encoding = OG_RAW;
    else {
        char name[40];
        if (!value.n || value.n >= sizeof name || memchr(value.p, 0, value.n))
            return og_error("invalid encoding");
        for (size_t i = 0; i < value.n; i++) {
            unsigned char ch = value.p[i];
            name[i] = ch >= 'A' && ch <= 'Z' ? ch + 32 : ch;
        }
        name[value.n] = 0;
        static const struct {
            og_encoding encoding;
            const char *name;
        } labels[] = {
            {OG_UTF8, "utf-8"}, {OG_UTF8, "utf8"}, {OG_UTF8, "unicode-1-1-utf-8"},
            {OG_UTF16LE, "utf-16"}, {OG_UTF16LE, "utf-16le"}, {OG_UTF16LE, "ucs-2"},
            {OG_UTF16LE, "csunicode"}, {OG_UTF16LE, "unicode"}, {OG_UTF16LE, "unicodefeff"},
            {OG_UTF16LE, "iso-10646-ucs-2"}, {OG_UTF16BE, "utf-16be"}, {OG_UTF16BE, "unicodefffe"},
            {OG_1252, "ascii"}, {OG_1252, "us-ascii"}, {OG_1252, "cp1252"}, {OG_1252, "cp819"},
            {OG_1252, "ibm819"}, {OG_1252, "l1"}, {OG_1252, "latin1"}, {OG_1252, "csisolatin1"},
            {OG_1252, "windows-1252"}, {OG_1252, "x-cp1252"}, {OG_1252, "ansi_x3.4-1968"},
            {OG_1252, "iso-8859-1"}, {OG_1252, "iso-ir-100"}, {OG_1252, "iso8859-1"},
            {OG_1252, "iso88591"}, {OG_1252, "iso_8859-1"}, {OG_1252, "iso_8859-1:1987"},
            {OG_USER_DEFINED, "x-user-defined"},
        };
        for (size_t i = 0; i < sizeof labels / sizeof *labels; i++) {
            if (!strcmp(name, labels[i].name)) {
                og.encoding = labels[i].encoding;
                return 0;
            }
        }
        return og_error("unsupported encoding");
    }
    return 0;
}

typedef struct {
    FILE *stream;
    og_encoding encoding;
    int pending;
} og_reader;

static void og_detect_bom(og_reader *input) {
    FILE *f = input->stream;
    int a = getc_unlocked(f);
    if (a == EOF)
        return;
    int b = EOF, c = EOF;
    if (a == 0xff || a == 0xfe || a == 0xef)
        b = getc_unlocked(f);
    if ((a == 0xff && b == 0xfe) || (a == 0xfe && b == 0xff)) {
        input->encoding = a == 0xff ? OG_UTF16LE : OG_UTF16BE;
        return;
    }
    if (a == 0xef && b == 0xbb) {
        c = getc_unlocked(f);
        if (c == 0xbf)
            return;
    }
    if ((c != EOF && ungetc(c, f) == EOF) || (b != EOF && ungetc(b, f) == EOF) ||
        ungetc(a, f) == EOF)
        og_error("cannot restore input prefix");
}

static int og_unit(og_reader *input) {
    int first = getc_unlocked(input->stream);
    if (first == EOF)
        return EOF;
    int second = getc_unlocked(input->stream);
    if (second == EOF)
        return 0xfffd;
    return input->encoding == OG_UTF16LE ? first | (second << 8) : (first << 8) | second;
}

// Malformed input consumes only the invalid prefix. Save a following
// non-surrogate or non-continuation byte for the next decoded scalar.
static int og_read_scalar(og_reader *input) {
    int pending = input->pending;
    input->pending = EOF;
    if (input->encoding == OG_UTF16LE || input->encoding == OG_UTF16BE) {
        int first = pending == EOF ? og_unit(input) : pending;
        if (first < 0xd800 || first >= 0xe000)
            return first;
        if (first >= 0xdc00)
            return 0xfffd;
        int next = og_unit(input);
        if (next < 0xdc00 || next >= 0xe000) {
            // A trailing partial code unit belongs to the same truncated
            // pair. Only a complete following unit starts another scalar.
            input->pending = feof(input->stream) ? EOF : next;
            return 0xfffd;
        }
        return 0x10000 + ((first - 0xd800) << 10) + next - 0xdc00;
    }
    int c = pending == EOF ? getc_unlocked(input->stream) : pending;
    if (c < 0x80)
        return c;
    if (input->encoding == OG_USER_DEFINED)
        return 0xf780 + c - 0x80;
    if (input->encoding == OG_1252) {
        static const unsigned short c1[] = {
            0x20ac, 0x81, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021,
            0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0x8d, 0x17d, 0x8f,
            0x90, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014,
            0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0x9d, 0x17e, 0x178,
        };
        return c < 0xa0 ? c1[c - 0x80] : c;
    }
    if (c < 0xc2 || c > 0xf4)
        return 0xfffd;
    int more = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
    int value = c & (0x3f >> more);
    int low = c == 0xe0 ? 0xa0 : c == 0xf0 ? 0x90 : 0x80;
    int high = c == 0xed ? 0x9f : c == 0xf4 ? 0x8f : 0xbf;
    while (more--) {
        int next = getc_unlocked(input->stream);
        if (next < low || next > high) {
            input->pending = next;
            return 0xfffd;
        }
        low = 0x80;
        high = 0xbf;
        value = (value << 6) | (next & 63);
    }
    return value;
}

static size_t og_encode_scalar(unsigned char *out, unsigned c) {
    if (c < 0x80) {
        out[0] = c;
        return 1;
    }
    unsigned more = c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
    out[0] = (more == 1 ? 0xc0 : more == 2 ? 0xe0 : 0xf0) | (c >> (6 * more));
    for (unsigned i = 1; i <= more; ++i)
        out[i] = 0x80 | ((c >> (6 * (more - i))) & 63);
    return more + 1;
}

// Preserve streaming on pipes. Only expressions requiring a whole subject
// pass EOF as the delimiter. Offsets always count decoded UTF-8 bytes.
static ssize_t og_decode(og_reader *input, char **buf, size_t *cap, int delimiter) {
    size_t n = 0;
    int c;
    while ((c = og_read_scalar(input)) != EOF) {
        if (*cap - n < 4) {
            if (*cap > PTRDIFF_MAX / 2) {
                og_error("decoded input too large");
                return -1;
            }
            size_t next = *cap ? *cap * 2 : 4096;
            char *p = realloc(*buf, next);
            if (!p) {
                og_error("allocation failed");
                return -1;
            }
            *cap = next;
            *buf = p;
        }
        n += og_encode_scalar((unsigned char *)*buf + n, c);
        if (c == delimiter)
            break;
    }
    return n ? (ssize_t)n : -1;
}

static o_num o_search_option(o_bytes name, o_bytes value) {
    if (og.initialized)
        return og_error("options must precede search");
#define OG_OPT(s) o_equal(name, O_BYTES(s))
    if (OG_OPT("regexp"))
        return og_add(value);
    if (OG_OPT("file"))
        return og_patterns_from(value);
    if (OG_OPT("encoding"))
        return og_encoding_option(value);
    if (OG_OPT("no-encoding"))
        og.encoding = OG_AUTO;
    else if (OG_OPT("fixed-strings"))
        og.fixed = 1;
    else if (OG_OPT("no-fixed-strings"))
        og.fixed = 0;
    else if (OG_OPT("ignore-case"))
        og.casing = 1;
    else if (OG_OPT("case-sensitive"))
        og.casing = 0;
    else if (OG_OPT("smart-case"))
        og.casing = 2;
    else if (OG_OPT("word-regexp")) {
        og.word = 1;
        og.full = 0;
    } else if (OG_OPT("line-regexp")) {
        og.full = 1;
        og.word = 0;
    } else if (OG_OPT("invert-match"))
        og.invert = 1;
    else if (OG_OPT("no-invert-match"))
        og.invert = 0;
    else if (OG_OPT("no-unicode"))
        og.bytes = 1;
    else if (OG_OPT("unicode"))
        og.bytes = 0;
    else if (OG_OPT("no-messages"))
        og.no_messages = 1;
    else if (OG_OPT("messages"))
        og.no_messages = 0;
    else if (OG_OPT("quiet"))
        og.quiet = 1;
    else if (OG_OPT("no-quiet"))
        og.quiet = 0;
    else if (OG_OPT("json"))
        og.mode = OG_JSON;
    else if (OG_OPT("count"))
        og.mode = OG_COUNT;
    else if (OG_OPT("count-matches"))
        og.mode = OG_OCCURRENCES;
    else if (OG_OPT("include-zero"))
        og.include_zero = 1;
    else if (OG_OPT("no-include-zero"))
        og.include_zero = 0;
    else if (OG_OPT("files-with-matches"))
        og.mode = OG_FILES;
    else if (OG_OPT("files-without-match"))
        og.mode = OG_WITHOUT;
    else if (OG_OPT("with-filename"))
        og.filename = 1;
    else if (OG_OPT("no-filename"))
        og.filename = 0;
    else if (OG_OPT("line-number")) {
        og.number = 1;
        og.hide_number = 0;
    } else if (OG_OPT("no-line-number")) {
        og.number = 0;
        og.hide_number = 1;
    } else if (OG_OPT("only-matching"))
        og.only = 1;
    else if (OG_OPT("no-only-matching"))
        og.only = 0;
    else if (OG_OPT("column"))
        og.column = 1;
    else if (OG_OPT("no-column"))
        og.column = 0;
    else if (OG_OPT("heading"))
        og.heading = 1;
    else if (OG_OPT("no-heading"))
        og.heading = 0;
    else if (OG_OPT("vimgrep"))
        og.vimgrep = og.column = og.filename = 1;
    else if (OG_OPT("replace")) {
        if (memchr(value.p, 0, value.n))
            return og_error("NUL in replacement");
        free(og.replacement);
        og.replacement = og_copy(value);
        if (!og.replacement)
            return og_error("allocation failed");
    } else if (OG_OPT("no-replace")) {
        free(og.replacement);
        og.replacement = NULL;
    } else if (OG_OPT("byte-offset"))
        og.offset = 1;
    else if (OG_OPT("no-byte-offset"))
        og.offset = 0;
    else if (OG_OPT("null"))
        og.nul = 1;
    else if (OG_OPT("no-null"))
        og.nul = 0;
    else if (OG_OPT("null-data"))
        og.null_data = 1;
    else if (OG_OPT("crlf"))
        og.crlf = 1;
    else if (OG_OPT("no-crlf"))
        og.crlf = 0;
    else if (OG_OPT("text") || OG_OPT("binary") || OG_OPT("no-binary") || OG_OPT("no-text")) {
        og.text = OG_OPT("text");
        og.search_binary = OG_OPT("binary");
    } else if (OG_OPT("passthru"))
        og.passthru = 1;
    else if (OG_OPT("no-passthru"))
        og.passthru = 0;
    else if (OG_OPT("stop-on-nonmatch")) {
        og.stop = 1;
        og.multiline = 0;
    } else if (OG_OPT("no-stop-on-nonmatch"))
        og.stop = 0;
    else if (OG_OPT("no-context-separator"))
        og.no_separator = 1;
    else if (OG_OPT("field-context-separator"))
        return og_separator(&og.context_sep, value);
    else if (OG_OPT("field-match-separator"))
        return og_separator(&og.match_sep, value);
    else if (OG_OPT("trim") || OG_OPT("no-trim"))
        og.trim = OG_OPT("trim");
    else if (OG_OPT("max-columns-preview") || OG_OPT("no-max-columns-preview"))
        og.preview = OG_OPT("max-columns-preview");
    else if (OG_OPT("max-columns")) {
        o_result x = o_parse_u64(value);
        if (!x.ok)
            return og_error("invalid --max-columns");
        og.columns = x.value;
    } else if (OG_OPT("context-separator")) {
        og.no_separator = 0;
        return og_separator(&og.group_sep, value);
    } else if (OG_OPT("context") || OG_OPT("before-context") || OG_OPT("after-context")) {
        o_result x = o_parse_u64(value);
        if (!x.ok)
            return og_error("invalid context line count");
        if (!OG_OPT("after-context"))
            og.before = x.value;
        if (!OG_OPT("before-context"))
            og.after = x.value;
    } else if (OG_OPT("max-count")) {
        o_result x = o_parse_u64(value);
        if (!x.ok)
            return og_error("invalid --max-count");
        og.max = x.value;
        og.limited = 1;
    } else if (OG_OPT("color") &&
               (o_equal(value, O_BYTES("never")) || o_equal(value, O_BYTES("auto"))))
        return 0;
    else if (OG_OPT("multiline") || OG_OPT("no-multiline")) {
        og.multiline = OG_OPT("multiline");
        if (og.multiline)
            og.stop = 0;
    } else if (OG_OPT("multiline-dotall") || OG_OPT("no-multiline-dotall"))
        og.dotall = OG_OPT("multiline-dotall");
    else if (OG_OPT("engine") || OG_OPT("pcre2") || OG_OPT("no-pcre2") ||
             OG_OPT("auto-hybrid-regex")) {
        og.automatic = OG_OPT("auto-hybrid-regex") || o_equal(value, O_BYTES("auto"));
        og.pcre = OG_OPT("pcre2") || o_equal(value, O_BYTES("pcre2"));
        if (OG_OPT("engine") && !og.automatic && !og.pcre && !o_equal(value, O_BYTES("default")))
            return og_error("invalid --engine");
    } else
        return og_error("unsupported search option");
#undef OG_OPT
    return 0;
}

// Rust regex accepts \uNNNN, \UNNNNNNNN and braced scalar escapes.
// Return the first byte after the escape so encoded delimiters are checked
// just like literal ones, before PCRE ever sees a rewritten expression.
static size_t og_scalar(const og_pattern *p, size_t i, unsigned *value) {
    unsigned width = p->text[i] == 'x' ? 2 : p->text[i] == 'u' ? 4 : 8;
    size_t at = i + 1;
    o_bool braces = at < p->size && p->text[at] == '{';
    if (braces)
        at++;
    size_t first = at;
    unsigned n = 0;
    while (at < p->size && (braces || at - first < width)) {
        int digit = og_hex(p->text[at]);
        if (digit < 0)
            break;
        n = n * 16 + digit;
        if (n > 0x10ffff)
            return 0;
        at++;
    }
    if (at == first || (n >= 0xd800 && n <= 0xdfff))
        return 0;
    if (braces ? at == p->size || p->text[at] != '}' : at - first != width)
        return 0;
    *value = n;
    return at + braces;
}

// Smart case depends on literal scalars, not syntax, group names or
// uppercase hex digits. Decoded escapes never take more bytes than their
// spelling. The caller allocates one scratch byte per pattern byte.
static size_t og_literals(const og_pattern *p, unsigned char *dst) {
    size_t n = 0, depth = 0;
    for (size_t i = 0; i < p->size; ++i) {
        unsigned char c = p->text[i];
        if (c == '\\' && i + 1 < p->size) {
            c = p->text[++i];
            if (c == 'x' || c == 'u' || c == 'U') {
                unsigned scalar;
                size_t end = og_scalar(p, i, &scalar);
                if (end) {
                    n += og_encode_scalar(dst + n, scalar);
                    i = end - 1;
                }
                continue;
            }
            if (c == 'p' || c == 'P') {
                if (i + 1 < p->size && p->text[++i] == '{')
                    while (i < p->size && p->text[i] != '}')
                        ++i;
                continue;
            }
            if (c && strchr("dswDSWbBAz<>", c))
                continue;
        } else if (c == '[') {
            if (i + 1 < p->size && p->text[i + 1] == ':') {
                while (i < p->size && p->text[i] != ']')
                    ++i;
            } else
                ++depth;
            continue;
        } else if (c == ']') {
            if (depth)
                --depth;
            continue;
        } else if (!depth && c == '(' && i + 2 < p->size && p->text[i + 1] == '?') {
            i += 2;
            if (p->text[i] == 'P' && i + 1 < p->size)
                ++i;
            if (p->text[i] == '<') {
                while (i < p->size && p->text[i] != '>')
                    ++i;
            } else {
                while (i < p->size && p->text[i] && strchr("imsRUux-", p->text[i]))
                    ++i;
                if (i < p->size && p->text[i] != ':' && p->text[i] != ')')
                    --i;
            }
            continue;
        } else if (!depth && c == '{') {
            while (i < p->size && p->text[i] != '}')
                ++i;
            continue;
        } else if (c && strchr(depth ? "^-&~" : ".^$|*+?()", c))
            continue;
        dst[n++] = c;
    }
    return n;
}

static int og_uppercase(void) {
    int error;
    size_t at;
    pcre2_code *code = pcre2_compile((const unsigned char *)"\\p{Uppercase}",
                                     PCRE2_ZERO_TERMINATED, PCRE2_UTF, &error, &at, NULL);
    if (!code)
        return -1;
    pcre2_match_data *m = pcre2_match_data_create_from_pattern(code, NULL);
    int found = m ? 0 : -1;
    o_bool literal = 0;
    for (size_t i = 0; i < og.length && !found; ++i) {
        og_pattern *p = &og.patterns[i];
        unsigned char *scratch = NULL;
        size_t n = p->size;
        if (n && !og.fixed && !og.pcre) {
            scratch = malloc(n);
            if (!scratch) {
                found = -1;
                break;
            }
            n = og_literals(p, scratch);
        }
        if (n) {
            literal = 1;
            int rc = pcre2_match(code, scratch ? scratch : p->text, n, 0, 0, m, NULL);
            if (rc != PCRE2_ERROR_NOMATCH)
                found = rc < 0 ? -1 : 1;
        }
        free(scratch);
    }
    pcre2_match_data_free(m);
    pcre2_code_free(code);
    return found ? found : !literal;
}

static o_bool og_forbidden(unsigned ch) {
    if (!ch && !og.text && !og.null_data)
        return 1;
    if (og.multiline)
        return 0;
    return og.null_data ? ch == 0 : ch == '\n' || (og.crlf && ch == '\r');
}

// Rust's Unicode word set includes combining marks and join controls,
// and excludes non-decimal numbers such as fractions. Use the same set
// for -w and every word assertion without changing user capture indices.
#define OG_WORD_CHARS "\\p{Alpha}\\p{M}\\p{Nd}\\p{Pc}\\p{Join_Control}"
#define OG_WORD "[" OG_WORD_CHARS "]"

static void og_boundary(FILE *out, unsigned char esc, o_bytes kind) {
    const char *word = og.bytes ? "\\w" : OG_WORD;
    if (esc == '<' || o_equal(kind, O_BYTES("start")))
        fprintf(out, "(?<!%s)(?=%s)", word, word);
    else if (esc == '>' || o_equal(kind, O_BYTES("end")))
        fprintf(out, "(?<=%s)(?!%s)", word, word);
    else if (o_equal(kind, O_BYTES("start-half")))
        fprintf(out, "(?<!%s)", word);
    else if (o_equal(kind, O_BYTES("end-half")))
        fprintf(out, "(?!%s)", word);
    else if (esc == 'b')
        fprintf(out, "(?(?<=%s)(?!%s)|(?=%s))", word, word, word);
    else
        fprintf(out, "(?(?<=%s)(?=%s)|(?!%s))", word, word, word);
}

// POSIX classes in Rust regex denote ASCII ranges even in Unicode mode.
// Spelling the members explicitly also lets Unicode simple case folding
// apply to the ASCII letters exactly as it does in a user-written range.
static size_t og_posix(FILE *out, const og_pattern *p, size_t at) {
    static const struct {
        const char *label, *ranges;
    } classes[] = {
        {"alnum", "0-9A-Za-z"}, {"alpha", "A-Za-z"}, {"ascii", "\\x00-\\x7f"},
        {"blank", "\\x09\\x20"}, {"cntrl", "\\x00-\\x1f\\x7f"}, {"digit", "0-9"},
        {"graph", "\\x21-\\x7e"}, {"lower", "a-z"}, {"print", "\\x20-\\x7e"},
        {"punct", "\\x21-\\x2f\\x3a-\\x40\\x5b-\\x60\\x7b-\\x7e"},
        {"space", "\\x09-\\x0d\\x20"}, {"upper", "A-Z"},
        {"word", "0-9A-Z_a-z"}, {"xdigit", "0-9A-Fa-f"},
    };
    if (at + 2 >= p->size || p->text[at + 1] != ':')
        return 0;
    o_bool negated = p->text[at + 2] == '^';
#ifndef PCRE2_ALT_EXTENDED_CLASS
    if (negated)
        return 0;
#endif
    size_t start = at + 2 + negated;
    for (size_t i = 0; i < sizeof classes / sizeof *classes; ++i) {
        size_t n = strlen(classes[i].label), end = start + n;
        if (end + 1 < p->size && p->text[end] == ':' && p->text[end + 1] == ']' &&
            !memcmp(p->text + start, classes[i].label, n)) {
            if (negated)
                fprintf(out, "[^%s]", classes[i].ranges);
            else
                fputs(classes[i].ranges, out);
            return end + 2;
        }
    }
    return 0;
}

// Normalize long General_Category names to the two-letter UCD codes
// PCRE2 accepts. A bare script name denotes Script in Rust regex, not
// Script_Extensions. Let PCRE2's own Unicode data identify script names.
static size_t og_property(FILE *out, const og_pattern *p, size_t at, o_bool inside) {
    static const struct {
        const char *label, *code;
    } categories[] = {
        {"other", "C"}, {"control", "Cc"}, {"format", "Cf"}, {"unassigned", "Cn"},
        {"privateuse", "Co"}, {"surrogate", "Cs"}, {"letter", "L"}, {"casedletter", "LC"},
        {"lowercaseletter", "Ll"}, {"modifierletter", "Lm"}, {"otherletter", "Lo"},
        {"titlecaseletter", "Lt"}, {"uppercaseletter", "Lu"}, {"mark", "M"},
        {"spacingmark", "Mc"}, {"enclosingmark", "Me"}, {"nonspacingmark", "Mn"},
        {"number", "N"}, {"decimalnumber", "Nd"}, {"digit", "Nd"},
        {"letternumber", "Nl"}, {"othernumber", "No"}, {"punctuation", "P"},
        {"connectorpunctuation", "Pc"}, {"dashpunctuation", "Pd"},
        {"closepunctuation", "Pe"}, {"finalpunctuation", "Pf"},
        {"initialpunctuation", "Pi"}, {"otherpunctuation", "Po"},
        {"openpunctuation", "Ps"}, {"symbol", "S"}, {"currencysymbol", "Sc"},
        {"modifiersymbol", "Sk"}, {"mathsymbol", "Sm"}, {"othersymbol", "So"},
        {"separator", "Z"}, {"lineseparator", "Zl"}, {"paragraphseparator", "Zp"},
        {"spaceseparator", "Zs"},
    };
    if (at + 2 >= p->size || p->text[at + 2] != '{')
        return 0;
    char key[96];
    size_t len = 0, end = at + 3;
    while (end < p->size && p->text[end] != '}') {
        unsigned char c = p->text[end++];
        if (c == '_' || c == '-' || c == ' ')
            continue;
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
        if (c == ':')
            c = '=';
        if (len + 1 >= sizeof key || (c != '=' && (c < 'a' || c > 'z')))
            return 0;
        key[len++] = c;
    }
    if (!len || end == p->size)
        return 0;
    key[len] = 0;
    unsigned char esc = p->text[at + 1];
    const char *name = key;
    if (!strncmp(name, "gc=", 3))
        name += 3;
    else if (!strncmp(name, "generalcategory=", 16))
        name += 16;
    else if (strchr(name, '='))
        return 0;
    for (size_t i = 0; i < sizeof categories / sizeof *categories; ++i) {
        if (!strcmp(name, categories[i].label) || !strcasecmp(name, categories[i].code)) {
            fprintf(out, "\\%c{%s}", esc, categories[i].code);
            return end + 1;
        }
    }
    if (name != key)
        return 0;
    if (!strcmp(name, "ascii")) {
        if (esc == 'P')
            fputs("[^\\x00-\\x7f]", out);
        else
            fputs(inside ? "\\x00-\\x7f" : "[\\x00-\\x7f]", out);
        return end + 1;
    }
    char script[sizeof key + 8];
    int error;
    size_t offset;
    int size = snprintf(script, sizeof script, "\\%c{sc=%s}", esc, name);
    pcre2_code *test = pcre2_compile((unsigned char *)script, size, PCRE2_UTF, &error, &offset, NULL);
    if (!test)
        return 0;
    pcre2_code_free(test);
    fputs(script, out);
    return end + 1;
}

// Keep the default syntax distinct from the PCRE2/auto extensions. Internal
// word assertions are added by the caller, outside the user expression.
static o_num og_pattern_text(const og_pattern *p, FILE *out) {
    o_bool strict = !og.pcre && !og.automatic;
    size_t bracket = SIZE_MAX;
    for (size_t i = 0; i < p->size; i++) {
        unsigned char c = p->text[i];
        if (strict && og_forbidden(c))
            return og_error("literal conflicts with record or binary delimiter");
        if (og.fixed) {
            if (c && strchr("^$\\.*+?()[]{}|", c))
                putc_unlocked('\\', out);
        } else if (c == '\\' && i + 1 < p->size) {
            unsigned char esc = p->text[i + 1];
            if (strict && esc && strchr("0123456789CEGHKNRVXZehgkQo", esc))
                return og_error("unsupported escape needs --pcre2 or --engine=auto");
            unsigned scalar = esc == 'n' ? '\n' : esc == 'r' ? '\r' : esc;
            size_t end = i + 2;
            o_bool unicode = !og.pcre && (esc == 'u' || esc == 'U');
            if (unicode || (strict && esc == 'x')) {
                end = og_scalar(p, i + 1, &scalar);
                if (!end)
                    return og_error("invalid hexadecimal or Unicode escape");
            }
            o_bool singleton = bracket == SIZE_MAX ||
                               (i == bracket + 1 && end < p->size && p->text[end] == ']');
            if ((strict || unicode) && singleton && og_forbidden(scalar))
                return og_error("literal conflicts with record or binary delimiter");
            if (!og.pcre && !og.bytes && (esc == 'w' || esc == 'W')) {
                if (esc == 'W')
                    fputs("[^" OG_WORD_CHARS "]", out);
                else
                    fputs(bracket == SIZE_MAX ? OG_WORD : OG_WORD_CHARS, out);
            } else if (strict && bracket != SIZE_MAX && esc && strchr("bB<>", esc)) {
                return og_error("word boundary inside character class");
            } else if (!og.pcre && bracket == SIZE_MAX && esc && strchr("bB<>", esc)) {
                o_bytes kind = {0};
                if (esc == 'b' && end + 1 < p->size && p->text[end] == '{' &&
                    p->text[end + 1] >= 'a' && p->text[end + 1] <= 'z') {
                    size_t at = ++end;
                    while (end < p->size && p->text[end] != '}')
                        ++end;
                    kind = (o_bytes){p->text + at, end - at};
                    if (end == p->size ||
                        (!o_equal(kind, O_BYTES("start")) && !o_equal(kind, O_BYTES("end")) &&
                         !o_equal(kind, O_BYTES("start-half")) &&
                         !o_equal(kind, O_BYTES("end-half")))) {
                        if (strict)
                            return og_error("invalid word boundary");
                        // Auto mode can still interpret this as PCRE2 syntax.
                        fwrite_unlocked(p->text + i, 1, 2, out);
                        ++i;
                        continue;
                    }
                    ++end;
                }
                og_boundary(out, esc, kind);
            } else if (!og.pcre && (esc == 'p' || esc == 'P')) {
                if (strict && og.bytes)
                    return og_error("Unicode properties require Unicode mode");
                size_t rewritten = og.bytes ? 0 : og_property(out, p, i, bracket != SIZE_MAX);
                if (rewritten)
                    end = rewritten;
                else
                    fwrite_unlocked(p->text + i, 1, end - i, out);
            } else if (og.bytes && scalar >= 128 &&
                       (unicode || (strict && esc == 'x' && p->text[i + 2] == '{'))) {
                if (bracket != SIZE_MAX)
                    return og_error("Unicode character in byte class");
                unsigned char bytes[4];
                size_t n = og_encode_scalar(bytes, scalar);
                fputs("(?:", out);
                fwrite_unlocked(bytes, 1, n, out);
                putc_unlocked(')', out);
            } else if (unicode) {
                fprintf(out, "\\x{%x}", scalar);
            } else if (!og.pcre && esc == 'v') {
                fputs("\\x0b", out);
            } else {
                fwrite_unlocked(p->text + i, 1, end - i, out);
            }
            i = end - 1;
            continue;
        } else if (strict && og.bytes && c >= 128) {
            if (bracket != SIZE_MAX)
                return og_error("Unicode character in byte class");
            size_t start = i;
            while (i + 1 < p->size && (p->text[i + 1] & 0xc0) == 0x80)
                ++i;
            fputs("(?:", out);
            fwrite_unlocked(p->text + start, 1, i + 1 - start, out);
            putc_unlocked(')', out);
            continue;
        } else if (c == '[') {
            if (bracket != SIZE_MAX && !og.pcre) {
                size_t end = og_posix(out, p, i);
                if (end) {
                    i = end - 1;
                    continue;
                }
            }
            bracket = i;
        } else if (c == ']')
            bracket = SIZE_MAX;
        else if (bracket == SIZE_MAX && strict && c == '(' && i + 2 < p->size) {
            if (p->text[i + 1] == '*')
                return og_error("backtracking verbs require --pcre2 or --engine=auto");
            if (p->text[i + 1] == '?') {
                size_t j = i + 2;
                if (p->text[j] == '<' && j + 1 < p->size)
                    ++j;
                if (p->text[j] && strchr("=!>|R(#&0123456789", p->text[j]))
                    return og_error("unsupported group needs --pcre2 or --engine=auto");
            }
        }
        putc_unlocked(c, out);
    }
    return 0;
}

// -U permits crossing records, but a literal or simple line-local regex
// can still stream. In particular a piped -m1 need not wait for EOF.
// Be conservative about classes, inline flags, anchors and PCRE extensions.
static o_bool og_needs_subject(void) {
    if (og.pcre || og.full || og.crlf)
        return 1;
    for (size_t i = 0; i < og.length; i++) {
        const og_pattern *p = &og.patterns[i];
        for (size_t j = 0; j < p->size; j++) {
            unsigned char c = p->text[j];
            if (c == (og.null_data ? 0 : '\n') || (og.crlf && c == '\r'))
                return 1;
            if (og.fixed)
                continue;
            if (c == '\\') {
                if (++j == p->size || !strchr("wd.+*?(){}[]^$|\\", p->text[j]))
                    return 1;
            } else if (c == '[') {
                // A positive class of ordinary printable literals and
                // ranges cannot contain either supported delimiter.
                size_t first = j + 1;
                for (++j; j < p->size && p->text[j] != ']'; ++j) {
                    c = p->text[j];
                    if (c < ' ' || c == '[' || c == '\\' || (j == first && c == '^'))
                        return 1;
                }
                if (j == p->size || j == first)
                    return 1;
            } else if (c == '^' || c == '$' ||
                       (c == '.' && (og.dotall || og.null_data)) ||
                       (c == '(' && j + 1 < p->size && p->text[j + 1] == '?'))
                return 1;
        }
    }
    return 0;
}

// Repeated -e and -f patterns are alternatives of a single expression
// in rg. Keep the compiled patterns separate (including large lists),
// but number captures consecutively and reject duplicate group names.
static o_num og_index_captures(size_t index, size_t *total) {
    og_pattern *p = &og.patterns[index];
    uint32_t count, names, width;
    PCRE2_SPTR table;
    pcre2_pattern_info(p->code, PCRE2_INFO_CAPTURECOUNT, &count);
    if (count > SIZE_MAX - *total)
        return og_error("too many capture groups");
    p->capture_base = *total;
    *total += count;
    pcre2_pattern_info(p->code, PCRE2_INFO_NAMECOUNT, &names);
    if (!names || !index)
        return 0;
    pcre2_pattern_info(p->code, PCRE2_INFO_NAMETABLE, &table);
    pcre2_pattern_info(p->code, PCRE2_INFO_NAMEENTRYSIZE, &width);
    for (size_t i = 0; i < names; i++) {
        // Two bytes of group number precede each NUL-terminated name.
        PCRE2_SPTR name = table + i * width + 2;
        for (size_t j = 0; j < index; j++)
            if (pcre2_substring_number_from_name(og.patterns[j].code, name) >= 0)
                return og_error("duplicate capture group name");
    }
    return 0;
}

static o_num o_search_init(void) {
    if (og.failed || og.initialized || !og.pattern_given)
        return og_error("missing pattern or invalid search state");
    if (og.multiline && !og_needs_subject())
        og.multiline = 0;
    if (og.column && !og.hide_number)
        og.number = 1;
    if (og.mode == OG_COUNT && og.only)
        og.mode = OG_OCCURRENCES;
    if (!og.limited)
        og.max = ~0ULL;
    o_bool insensitive = og.casing != 0;
    if (og.casing == 2) {
        int upper = og_uppercase();
        if (upper < 0)
            return og_error("invalid smart-case pattern");
        insensitive = !upper;
    }
    uint32_t flags = og.bytes ? 0 : PCRE2_UTF | PCRE2_UCP | PCRE2_MATCH_INVALID_UTF;
#ifdef PCRE2_ALT_EXTENDED_CLASS
    if (!og.pcre && !og.fixed)
        flags |= PCRE2_ALT_EXTENDED_CLASS;
#endif
    if (og.multiline)
        flags |= PCRE2_MULTILINE | (og.dotall ? PCRE2_DOTALL : 0);
    if (og.null_data)
        flags |= PCRE2_DOLLAR_ENDONLY;
    if (insensitive)
        flags |= PCRE2_CASELESS;
    size_t groups = 0;
    for (size_t i = 0; i < og.length; i++) {
        og_pattern *p = &og.patterns[i];
        // Assertions may expand by much more than the original input.
        // Grow on demand and compile with the exact byte length (NUL-safe).
        char *regex = NULL;
        size_t length = 0;
        FILE *out = open_memstream(&regex, &length);
        if (!out)
            return og_error("allocation failed");
        if (og.multiline && og.crlf)
            fputs("(*ANYCRLF)", out);
        const char *right = "";
        if (og.word) {
            o_bool unicode = !og.bytes && !og.pcre;
            fputs(unicode ? "(?<!" OG_WORD ")(?:" : "(?<!\\w)(?:", out);
            right = unicode ? ")(?!" OG_WORD ")" : ")(?!\\w)";
        } else if (og.full) {
            fputs(og.multiline ? "^(?:" : "\\A(?:", out);
            right = og.multiline ? ")$" : ")\\z";
        }
        o_num invalid = og_pattern_text(p, out);
        fputs(right, out);
        int failed = ferror(out);
        if (fclose(out) || failed || invalid) {
            free(regex);
            return invalid ? invalid : og_error("pattern expansion failed");
        }
        int err;
        PCRE2_SIZE offset;
        p->code = pcre2_compile((unsigned char *)regex, length, flags, &err, &offset, NULL);
        free(regex);
        if (!p->code) {
            unsigned char msg[256] = "invalid regular expression";
            pcre2_get_error_message(err, msg, sizeof msg);
            return og_error((char *)msg);
        }
        if (og.length > 1 && og_index_captures(i, &groups))
            return 2;
        // The interpreter remains available when executable memory is disabled.
        (void)pcre2_jit_compile(p->code, PCRE2_JIT_COMPLETE);
        p->match = pcre2_match_data_create_from_pattern(p->code, NULL);
        if (!p->match)
            return og_error("allocation failed");
    }
    if (og.mode == OG_JSON)
        og.start = og_time_ns();
    og.initialized = 1;
    return 0;
}

// Earliest match wins, breaking ties in CLI order.
static og_pattern *og_find(o_bytes line, size_t at) {
    og_pattern *winner = NULL;
    size_t first = SIZE_MAX;
    for (size_t i = 0; i < og.length; i++) {
        og_pattern *p = &og.patterns[i];
        int rc = pcre2_match(p->code, line.p, line.n, at, 0, p->match, NULL);
        if (rc == PCRE2_ERROR_NOMATCH)
            continue;
        if (rc < 0) {
            og_error("pattern matching failed");
            return NULL;
        }
        p->captures = (unsigned)rc;
        PCRE2_SIZE *ov = pcre2_get_ovector_pointer(p->match);
        if (ov[0] < first) {
            first = ov[0];
            winner = p;
        }
        if (first == at)
            break;
    }
    return winner;
}

// A zero-length match advances by a Unicode scalar or one raw byte.
// Suppress an empty match immediately following a nonempty one.
static og_pattern *og_next(o_bytes line, og_pattern *previous) {
    PCRE2_SIZE *ov = pcre2_get_ovector_pointer(previous->match);
    size_t end = ov[1];
    if (ov[0] != end) {
        og_pattern *p = og_find(line, end);
        if (!p)
            return NULL;
        PCRE2_SIZE *span = pcre2_get_ovector_pointer(p->match);
        if (span[0] != end || span[1] != end)
            return p;
    }
    if (end >= line.n)
        return NULL;
    end++;
    if (!og.bytes)
        while (end < line.n && (line.p[end] & 0xc0) == 0x80)
            end++;
    return og_find(line, end);
}

static int og_delimiter(void) { return og.null_data ? 0 : '\n'; }

static void og_path(o_bytes path, int sep) {
    o_put_bytes(path, 0);
    putchar_unlocked(og.nul ? 0 : sep);
}

static void og_binary_message(o_bytes path, o_num offset, o_bool stopped) {
    if (og.filename) {
        o_put_bytes(path, 0);
        fputs(": ", stdout);
    }
    if (stopped)
        fputs("WARNING: stopped searching binary file after match", stdout);
    else
        fputs("binary file matches", stdout);
    printf(" (found \"\\0\" byte around offset %llu)\n", offset);
}

static void og_binary_notice(o_bytes path, o_num offset) {
    og_binary_message(path, offset, 0);
}

static void og_prefix(o_bytes path, o_num number, o_num offset, o_num column, int sep) {
    o_bytes delimiter = sep == ':' ? og.match_sep : og.context_sep;
    if (!delimiter.p)
        delimiter = sep == ':' ? O_BYTES(":") : O_BYTES("-");
    if (og.filename && !og.heading) {
        o_put_bytes(path, 0);
        if (og.nul)
            putchar_unlocked(0);
        else
            o_put_bytes(delimiter, 0);
    }
    if (og.number) {
        o_put_num(number, 0);
        o_put_bytes(delimiter, 0);
    }
    if (og.column && column) {
        o_put_num(column, 0);
        o_put_bytes(delimiter, 0);
    }
    if (og.offset) {
        o_put_num(offset, 0);
        o_put_bytes(delimiter, 0);
    }
}

// rg's replacement syntax uses $0, $name, ${name} and $$.
static o_num og_replace(FILE *out, og_pattern *p, o_bytes line) {
    size_t n = 0;
    const char *r = og.replacement;
    while (*r) {
        if (*r != '$') {
            fputc_unlocked(*r++, out);
            n++;
            continue;
        }
        r++;
        if (*r == '$') {
            r++;
            fputc_unlocked('$', out);
            n++;
            continue;
        }
        o_bool braced = *r == '{';
        const char *key = r + braced;
        const char *end = key;
        while ((*end >= 'A' && *end <= 'Z') || (*end >= 'a' && *end <= 'z') ||
               (*end >= '0' && *end <= '9') || *end == '_')
            end++;
        if (end == key || (braced && *end != '}')) {
            fputc_unlocked('$', out);
            n++;
            continue;
        }
        r = end + braced;
        o_result index = o_parse_u64((o_bytes){(unsigned char *)key, end - key});
        o_num id = index.value;
        if (!index.ok) {
            if (end - key > 128)
                continue;
            unsigned char name[129];
            memcpy(name, key, end - key);
            name[end - key] = 0;
            int group = pcre2_substring_number_from_name(p->code, name);
            if (group < 0)
                continue;
            id = group;
        } else if (id) {
            if (id <= p->capture_base)
                continue;
            id -= p->capture_base;
        }
        if (id >= p->captures)
            continue;
        PCRE2_SIZE *pair = pcre2_get_ovector_pointer(p->match) + 2 * id;
        if (pair[0] == PCRE2_UNSET || pair[1] < pair[0] || pair[1] > line.n)
            continue;
        fwrite_unlocked(line.p + pair[0], 1, pair[1] - pair[0], out);
        n += pair[1] - pair[0];
    }
    return n;
}

typedef struct {
    o_bytes text;
    o_num number, offset;
    o_bool terminated;
} og_row;

// A JSON row is serialized to a bounded-lifetime buffer so bytes_printed
// measures exactly the bytes emitted, including escaping and line breaks.
static size_t og_utf8_prefix(o_bytes text) {
    for (size_t i = 0; i < text.n;) {
        size_t start = i;
        unsigned c = text.p[i++];
        if (c < 0x80)
            continue;
        if (c < 0xc2 || c > 0xf4)
            return start;
        unsigned extra = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        if (text.n - i < extra)
            return start;
        unsigned first = text.p[i];
        // Reject overlong forms, surrogates and scalars above U+10FFFF.
        if ((c == 0xe0 && first < 0xa0) || (c == 0xed && first >= 0xa0) ||
            (c == 0xf0 && first < 0x90) || (c == 0xf4 && first >= 0x90))
            return start;
        while (extra--)
            if ((text.p[i++] & 0xc0) != 0x80)
                return start;
    }
    return text.n;
}

static void og_json_data(FILE *out, o_bytes text) {
    if (og_utf8_prefix(text) != text.n) {
        static const char alphabet[] =
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        fputs("{\"bytes\":\"", out);
        for (size_t i = 0; i < text.n; i += 3) {
            size_t left = text.n - i;
            unsigned x = text.p[i] << 16;
            if (left > 1)
                x |= text.p[i + 1] << 8;
            if (left > 2)
                x |= text.p[i + 2];
            fputc(alphabet[x >> 18], out);
            fputc(alphabet[(x >> 12) & 63], out);
            fputc(left > 1 ? alphabet[(x >> 6) & 63] : '=', out);
            fputc(left > 2 ? alphabet[x & 63] : '=', out);
        }
    } else {
        fputs("{\"text\":\"", out);
        for (size_t i = 0; i < text.n; i++) {
            unsigned char ch = text.p[i];
            switch (ch) {
            case '"':
                fputs("\\\"", out);
                break;
            case '\\':
                fputs("\\\\", out);
                break;
            case '\n':
                fputs("\\n", out);
                break;
            case '\r':
                fputs("\\r", out);
                break;
            case '\t':
                fputs("\\t", out);
                break;
            case '\f':
                fputs("\\f", out);
                break;
            case '\b':
                fputs("\\b", out);
                break;
            default:
                if (ch < 32)
                    fprintf(out, "\\u%04x", ch);
                else
                    fputc(ch, out);
            }
        }
    }
    fputs("\"}", out);
}

static o_num og_time_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        o_fail("cannot read search timer");
    return (o_num)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static void og_json_time(o_num ns) {
    printf("{\"secs\":%llu,\"nanos\":%llu,\"human\":\"%.6fs\"}", ns / 1000000000, ns % 1000000000,
           (double)ns / 1000000000.0);
}

static void og_json_stats(og_stats s) {
    fputs("{\"elapsed\":", stdout);
    og_json_time(s.elapsed);
    printf(",\"searches\":%llu,\"searches_with_match\":%llu,\"bytes_searched\":%llu,"
           "\"bytes_printed\":%llu,\"matched_lines\":%llu,\"matches\":%llu}",
           s.searches, s.hits, s.searched, s.printed, s.lines, s.matches);
}

static void og_json_end(o_bytes path, o_num started, o_num bytes, o_num lines, o_bool binary,
                        o_num binary_offset) {
    og.file.elapsed = og_time_ns() - started;
    og.file.searched = bytes;
    og.file.searches = 1;
    og.file.lines = lines;
    og.file.hits = lines != 0;
    if (og.file.printed) {
        fputs("{\"type\":\"end\",\"data\":{\"path\":", stdout);
        og_json_data(stdout, path);
        fputs(",\"binary_offset\":", stdout);
        if (binary)
            printf("%llu", binary_offset);
        else
            fputs("null", stdout);
        fputs(",\"stats\":", stdout);
        og_json_stats(og.file);
        fputs("}}\n", stdout);
    }
    og.total.elapsed += og.file.elapsed;
    og.total.searches++;
    og.total.hits += og.file.hits;
    og.total.searched += bytes;
    og.total.printed += og.file.printed;
    og.total.lines += lines;
    og.total.matches += og.file.matches;
    og.file = (og_stats){0};
}

static o_num og_occurrences(og_row row, o_bytes line, og_pattern *match) {
    // Count mode credits each selected row at least once, including
    // inverted selections and an empty match at the end of input.
    o_num count = 1;
    while (match && (match = og_next(line, match))) {
        if (!row.terminated && pcre2_get_ovector_pointer(match->match)[0] == line.n)
            break;
        count++;
    }
    return count;
}

// PCRE spans are offsets in the full subject. A JSON event's coordinates
// are relative to its first record, even when it covers several records.
static void og_json_span(FILE *out, o_bytes line, og_pattern *match, size_t origin) {
    PCRE2_SIZE *span = pcre2_get_ovector_pointer(match->match);
    fputs("{\"match\":", out);
    og_json_data(out, (o_bytes){line.p + span[0], span[1] - span[0]});
    if (og.replacement) {
        size_t length = 0;
        char *data = NULL;
        FILE *sub = open_memstream(&data, &length);
        if (!sub)
            o_fail("cannot allocate replacement");
        og_replace(sub, match, line);
        if (ferror(sub) || fclose(sub))
            o_fail("cannot render replacement");
        fputs(",\"replacement\":", out);
        og_json_data(out, (o_bytes){(unsigned char *)data, length});
        free(data);
    }
    fprintf(out, ",\"start\":%zu,\"end\":%zu}", span[0] - origin, span[1] - origin);
}

typedef struct {
    char *data;
    size_t size, hits;
} og_spans;

static void og_json_event(o_bytes path, og_row row, o_bytes line, og_pattern *match, o_bool context,
                          const og_spans *spans) {
    if (og.quiet) {
        if (!context)
            og.file.matches += spans ? spans->hits : og_occurrences(row, line, match);
        return;
    }
    char *record = NULL;
    size_t size = 0;
    FILE *out = open_memstream(&record, &size);
    if (!out)
        o_fail("cannot allocate JSON event");
    if (!og.file.printed) {
        fputs("{\"type\":\"begin\",\"data\":{\"path\":", out);
        og_json_data(out, path);
        fputs("}}\n", out);
    }
    fprintf(out, "{\"type\":\"%s\",\"data\":{\"path\":", context ? "context" : "match");
    og_json_data(out, path);
    fputs(",\"lines\":", out);
    og_json_data(out, (o_bytes){row.text.p, row.text.n + row.terminated});
    fputs(",\"line_number\":", out);
    if (og.hide_number)
        fputs("null", out);
    else
        fprintf(out, "%llu", row.number);
    fprintf(out, ",\"absolute_offset\":%llu,\"submatches\":[", row.offset);
    size_t hits = 0;
    if (spans) {
        hits = spans->hits;
        fwrite_unlocked(spans->data, 1, spans->size, out);
    }
    for (; match; match = og_next(line, match)) {
        PCRE2_SIZE *span = pcre2_get_ovector_pointer(match->match);
        if (span[0] > span[1] || span[1] > line.n) {
            og_error("invalid pattern span");
            break;
        }
        if ((!row.terminated || og.multiline) && span[0] == line.n)
            break;
        if (hits++)
            fputc(',', out);
        og_json_span(out, line, match, 0);
    }
    if (!context)
        og.file.matches += hits;
    fputs("]}}\n", out);
    if (ferror(out) || fclose(out))
        o_fail("JSON event write failed");
    o_put_bytes((o_bytes){(unsigned char *)record, size}, 0);
    og.file.printed += size;
    free(record);
}

static void og_json_row(o_bytes path, og_row row, o_bytes line, og_pattern *match, o_bool context) {
    og_json_event(path, row, line, match, context, NULL);
}

static void og_end(o_bool terminated) {
    if (!terminated && og.crlf)
        putchar_unlocked('\r');
    putchar_unlocked(og_delimiter());
}

typedef struct {
    size_t from, to;
} og_range;

// Keep ASCII previews cheap and only ask the existing Unicode engine
// about potential grapheme clusters. Invalid bytes remain in the output.
static size_t og_preview_end(o_bytes text) {
    size_t pos = 0, valid_end = 0;
    for (o_num i = 0; i < og.columns && pos < text.n; ++i) {
        unsigned c = text.p[pos];
        if (c < 128 && (pos + 1 == text.n || text.p[pos + 1] < 128)) {
            ++pos;
            if (c == '\r' && pos < text.n && text.p[pos] == '\n')
                ++pos;
            continue;
        }
        og_pattern *g = &og.grapheme;
        if (!g->code) {
            int error;
            size_t offset;
            g->code = pcre2_compile((const unsigned char *)"\\X", 2,
                                    PCRE2_UTF | PCRE2_ANCHORED,
                                    &error, &offset, NULL);
            if (!g->code || !(g->match = pcre2_match_data_create_from_pattern(g->code, NULL)))
                o_fail("cannot allocate Unicode preview");
        }
        // Validate the run once rather than rechecking the rest of the
        // row at each grapheme. The interpreter pairs adjacent regional
        // indicators correctly even on PCRE2 builds whose JIT does not.
        if (pos >= valid_end)
            valid_end = pos + og_utf8_prefix((o_bytes){text.p + pos, text.n - pos});
        if (pos < valid_end && pcre2_match(g->code, text.p + pos, valid_end - pos, 0,
                                           PCRE2_NO_UTF_CHECK, g->match, NULL) > 0) {
            pos += pcre2_get_ovector_pointer(g->match)[1];
            continue;
        }
        // One malformed scalar consumes only its valid UTF-8 prefix.
        ++pos;
        if (c < 0xc2 || c > 0xf4)
            continue;
        unsigned more = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        unsigned low = c == 0xe0 ? 0xa0 : c == 0xf0 ? 0x90 : 0x80;
        unsigned high = c == 0xed ? 0x9f : c == 0xf4 ? 0x8f : 0xbf;
        while (more-- && pos < text.n && text.p[pos] >= low && text.p[pos] <= high) {
            ++pos;
            low = 0x80;
            high = 0xbf;
        }
    }
    return pos;
}

// Match coordinates always refer to the untrimmed input. The column limit
// includes the record terminator, but a preview never splits a grapheme.
static void og_display_ranges(o_bytes text, o_bool terminated, o_bool context, og_pattern *match,
                              o_bytes line, const og_range *ranges, size_t count) {
    if (og.trim)
        while (text.n && (*text.p == ' ' || *text.p == '\t' || *text.p == '\v' || *text.p == '\f' ||
                          *text.p == '\r')) {
            ++text.p;
            --text.n;
        }
    if (!og.columns || text.n + terminated <= og.columns) {
        o_put_bytes(text, 0);
        return;
    }
    size_t cut = 0;
    if (og.preview) {
        cut = og_preview_end(text);
        // A replacement can place a record terminator at the end of
        // the preview. The omission marker belongs on the same line.
        size_t visible = cut;
        if (visible && text.p[visible - 1] == og_delimiter()) {
            --visible;
            if (og.crlf && visible && text.p[visible - 1] == '\r')
                --visible;
        }
        o_put_bytes((o_bytes){text.p, visible}, 0);
    }
    if (ranges || (match && og.column && !og.only && !og.vimgrep)) {
        o_num more = 0;
        if (ranges) {
            for (size_t i = 0; i < count; ++i)
                if (!og.preview || line.p + ranges[i].from >= text.p + cut)
                    ++more;
        } else {
            do {
                size_t from = pcre2_get_ovector_pointer(match->match)[0];
                if (!og.preview || line.p + from >= text.p + cut)
                    ++more;
            } while ((match = og_next(line, match)));
        }
        if (og.preview)
            printf(" [... %llu more %s]", more, more == 1 ? "match" : "matches");
        else
            printf("[Omitted long line with %llu matches]", more);
    } else if (og.preview)
        fputs(" [... omitted end of long line]", stdout);
    else
        fputs(context ? "[Omitted long context line]" : "[Omitted long matching line]", stdout);
}

static void og_display(o_bytes text, o_bool terminated, o_bool context, og_pattern *match,
                       o_bytes line) {
    og_display_ranges(text, terminated, context, match, line, NULL, 0);
}

static void og_replaced_row(o_bytes path, og_row row, o_bytes line, og_pattern *match);

static void og_render(o_bytes path, og_row row, o_bytes line, og_pattern *match) {
    if (!match) {
        og_prefix(path, row.number, row.offset, 0, ':');
        og_display(row.text, row.terminated, 0, NULL, line);
        og_end(row.terminated);
        return;
    }
    if (og.replacement && (og.vimgrep || og.trim || og.columns)) {
        og_replaced_row(path, row, line, match);
        return;
    }
    size_t cursor = 0, output = 0;
    o_bool repeat = og.only || og.vimgrep, first = 1;
    do {
        PCRE2_SIZE *ov = pcre2_get_ovector_pointer(match->match);
        if (ov[0] < cursor || ov[1] < ov[0] || ov[1] > line.n) {
            og_error("invalid pattern span");
            return;
        }
        output += ov[0] - cursor;
        if (!row.terminated && ov[0] == line.n && (repeat || og.replacement)) {
            if (first) {
                og_prefix(path, row.number, row.offset, 0, ':');
                og_display(row.text, row.terminated, 0, NULL, line);
                og_end(row.terminated);
                return;
            }
            break;
        }
        if (repeat || first)
            og_prefix(path, row.number, row.offset + (repeat ? output : 0), output + 1, ':');
        if (og.replacement) {
            if (!og.only)
                o_put_bytes((o_bytes){line.p + cursor, ov[0] - cursor}, 0);
            output += og_replace(stdout, match, line);
        } else {
            size_t size = ov[1] - ov[0];
            og_display(og.only ? (o_bytes){line.p + ov[0], size} : row.text,
                       !og.only && row.terminated, 0, match, line);
            output += size;
        }
        first = 0;
        cursor = ov[1];
        if (repeat)
            og_end(!og.only && row.terminated);
        if (!repeat && !og.replacement)
            break;
    } while ((match = og_next(line, match)));
    if (!repeat) {
        if (og.replacement)
            o_put_bytes((o_bytes){row.text.p + cursor, row.text.n - cursor}, 0);
        og_end(row.terminated);
    }
}

// Retain at most the requested preceding lines. Already printed context
// never enters the queue. Adjacent selected groups therefore join naturally.
typedef struct og_pending {
    og_row row;
    struct og_pending *next;
} og_pending;

typedef struct {
    og_pending *head, *tail;
    o_num length, last, remaining;
} og_context;

static void og_context_line(o_bytes path, og_row row) {
    o_bytes line = row.text;
    if (og.crlf && row.terminated && line.n && line.p[line.n - 1] == '\r')
        line.n--;
    // Inverted searches can have matching subspans in context rows.
    if (og.multiline && row.terminated)
        line.n = row.text.n + 1;
    og_pattern *match = og.invert && (og.mode == OG_JSON || og.column) ? og_find(line, 0) : NULL;
    if (og.mode == OG_JSON) {
        og_json_row(path, row, line, match, 1);
        return;
    }
    o_num column = match ? pcre2_get_ovector_pointer(match->match)[0] + 1 : 0;
    og_prefix(path, row.number, row.offset, column, '-');
    og_display(row.text, row.terminated, 1, NULL, row.text);
    og_end(row.terminated);
}

static void og_pop(og_context *ctx) {
    og_pending *node = ctx->head;
    ctx->head = node->next;
    if (!ctx->head)
        ctx->tail = NULL;
    ctx->length--;
    if (!og.multiline)
        free((void *)node->row.text.p);
    free(node);
}

static void og_before(og_context *ctx, o_bytes path, og_row row) {
    if (og.passthru || ctx->remaining) {
        og_context_line(path, row);
        ctx->last = row.number;
        if (ctx->remaining)
            ctx->remaining--;
    } else if (og.before) {
        if (ctx->length == og.before)
            og_pop(ctx);
        og_pending *node = malloc(sizeof *node);
        if (!node) {
            og_error("context allocation failed");
            return;
        }
        // Streaming reuses its input buffer. A multiline row is already
        // backed by the resident subject until the context queue drains.
        if (!og.multiline) {
            o_bytes original = {row.text.p, row.text.n + row.terminated};
            row.text.p = (unsigned char *)og_copy(original);
            if (!row.text.p) {
                free(node);
                og_error("context allocation failed");
                return;
            }
        }
        *node = (og_pending){.row = row};
        if (ctx->tail)
            ctx->tail->next = node;
        else
            ctx->head = node;
        ctx->tail = node;
        ctx->length++;
    }
}

static void og_flush_until(og_context *ctx, o_bytes path, og_row row, size_t limit) {
    o_num first = ctx->head ? ctx->head->row.number : row.number;
    if (og.mode != OG_JSON && (og.before || og.after) && !og.no_separator && ctx->last &&
        first > ctx->last + 1) {
        o_put_bytes(og.group_sep.p ? og.group_sep : O_BYTES("--"), 0);
        og_end(0);
    }
    while (ctx->head && ctx->head->row.offset + ctx->head->row.text.n <= limit) {
        og_context_line(path, ctx->head->row);
        og_pop(ctx);
    }
    ctx->last = row.number;
    ctx->remaining = og.after;
}

static void og_flush_before(og_context *ctx, o_bytes path, og_row row) {
    og_flush_until(ctx, path, row, SIZE_MAX);
}

static void og_begin_output(o_bytes path) {
    if (og.heading && og.filename) {
        if (og.printed)
            putchar_unlocked(og_delimiter());
        og_path(path, og_delimiter());
    } else if (og.printed && !og.no_separator && (og.before || og.after)) {
        o_put_bytes(og.group_sep.p ? og.group_sep : O_BYTES("--"), 0);
        og_end(0);
    }
    og.printed = 1;
}

// A match covers the records containing its bytes. If it ends immediately
// after a delimiter, the following record is not part of that match.
static size_t og_until(o_bytes text, size_t at) {
    const unsigned char *p = memchr(text.p + at, og_delimiter(), text.n - at);
    return p ? (size_t)(p - text.p) + 1 : text.n;
}

static og_row og_record(o_bytes text, size_t at, o_num number) {
    size_t end = og_until(text, at);
    o_bool terminated = text.p[end - 1] == og_delimiter();
    return (og_row){{text.p + at, end - at - terminated}, number, at, terminated};
}

static size_t og_after(og_row row) {
    return row.offset + row.text.n + row.terminated;
}

static void og_multiline_line(o_bytes path, og_row row, size_t column) {
    og_prefix(path, row.number, row.offset, column, ':');
    og_display(row.text, row.terminated, 0, NULL, row.text);
    // Column-aware multiline rendering reconstructs each line break.
    og_end(row.terminated &&
           ((!og.column && !og.replacement) || o_ends_with(row.text, O_BYTES("\r"))));
}

// Each -o fragment uses the offset of the match, including continuations
// on later records. --vimgrep instead prints the first record of each hit.
static void og_fragment(o_bytes path, o_bytes text, og_row *row, size_t group, size_t origin,
                        size_t from, size_t to) {
    if (from >= text.n || to > text.n)
        return;
    while (og_after(*row) <= from)
        *row = og_record(text, og_after(*row), row->number + 1);
    if (from == to && (og.only || from == row->offset))
        return;
    if (!og.only) {
        og_row adjusted = *row;
        adjusted.offset += origin;
        og_multiline_line(path, adjusted, from - row->offset + 1);
        return;
    }
    for (;;) {
        size_t end = row->offset + row->text.n;
        if (og.crlf && row->terminated && row->text.n && text.p[end - 1] == '\r')
            end--;
        size_t lo = from > row->offset ? from : row->offset;
        size_t hi = to < end ? to : end;
        if (hi > lo) {
            og_prefix(path, row->number, origin + from, from - group + 1, ':');
            og_display((o_bytes){text.p + lo, hi - lo}, 0, 0, NULL, text);
            og_end(0);
        }
        if (og_after(*row) >= to)
            break;
        *row = og_record(text, og_after(*row), row->number + 1);
    }
}

// A replacement may remove or add line breaks. Offsets and line numbers
// inside a contiguous group follow the transformed bytes. The next group
// starts with its original input coordinates again.
typedef struct {
    FILE *stream;
    char *data;
    size_t size, cursor, written;
    og_range *ranges;
    size_t count, capacity;
} og_rewrite;

static void og_rewrite_match(og_rewrite *w, o_bytes text, og_pattern *match, o_bool track) {
    size_t *span = pcre2_get_ovector_pointer(match->match);
    size_t prefix = span[0] - w->cursor;
    fwrite_unlocked(text.p + w->cursor, 1, prefix, w->stream);
    w->written += prefix;
    size_t from = w->written;
    w->written += og_replace(w->stream, match, text);
    w->cursor = span[1];
    if (track) {
        if (w->capacity == w->count) {
            if (w->capacity > PTRDIFF_MAX / 2 / sizeof(og_range))
                o_fail("too many replacements");
            w->capacity = w->capacity ? 2 * w->capacity : 16;
            og_range *next = realloc(w->ranges, w->capacity * sizeof(og_range));
            if (!next)
                o_fail("cannot allocate replacement offsets");
            w->ranges = next;
        }
        w->ranges[w->count++] = (og_range){from, w->written};
    }
}

static o_bytes og_rewrite_close(og_rewrite *w, o_bytes text, size_t end) {
    fwrite_unlocked(text.p + w->cursor, 1, end - w->cursor, w->stream);
    int failed = ferror(w->stream);
    if (fclose(w->stream) || failed)
        o_fail("cannot render replacement");
    return (o_bytes){(unsigned char *)w->data, w->size};
}

// Vim needs the fully transformed row once per hit. Trimming and length
// limits also operate on transformed bytes, keeping original row numbers
// and the untrimmed coordinates of the rewritten spans.
static void og_replaced_row(o_bytes path, og_row row, o_bytes line, og_pattern *match) {
    og_rewrite w = {0};
    w.stream = open_memstream(&w.data, &w.size);
    if (!w.stream)
        o_fail("cannot allocate row replacement");
    do {
        size_t *span = pcre2_get_ovector_pointer(match->match);
        if (span[0] < w.cursor || span[1] < span[0] || span[1] > line.n) {
            og_error("invalid pattern span");
            break;
        }
        if (!row.terminated && span[0] == line.n)
            break;
        og_rewrite_match(&w, line, match, 1);
    } while ((match = og_next(line, match)));
    o_bytes output = og_rewrite_close(&w, row.text, row.text.n);
    if (!og.failed && !w.count)
        og_render(path, row, line, NULL);
    o_bool repeat = og.only || og.vimgrep;
    for (size_t i = 0; i < w.count && !og.failed; ++i) {
        og_range span = w.ranges[i];
        og_prefix(path, row.number, row.offset + (repeat ? span.from : 0), span.from + 1, ':');
        if (og.only) {
            o_bytes part = {output.p + span.from, span.to - span.from};
            og_display(part, 0, 0, NULL, part);
        } else
            og_display_ranges(output, row.terminated, 0, NULL, output, w.ranges, w.count);
        og_end(!og.only && row.terminated);
        if (!repeat)
            break;
    }
    free(w.ranges);
    free(w.data);
}

static void og_rewrite_finish(og_rewrite *w, o_bytes path, o_bytes text, og_row first, size_t end,
                              size_t column) {
    o_bytes output = og_rewrite_close(w, text, end);
    if (w->count && output.n) {
        og_row row = og_record(output, 0, first.number);
        for (size_t i = 0; i < w->count; i++)
            og_fragment(path, output, &row, 0, first.offset, w->ranges[i].from, w->ranges[i].to);
    } else {
        size_t at = 0;
        while (at < output.n) {
            og_row row = og_record(output, at, first.number++);
            at = og_after(row);
            row.offset += first.offset;
            og_multiline_line(path, row, column);
        }
    }
    free(w->ranges);
    free(w->data);
}

// Walk records and match spans together. A run can cover several records,
// and another match can begin in its last record. Emit each covered record
// once, counting occurrences independently of printed rows and context.
static void og_multiline_rows(o_bytes text, o_bytes path, o_num *selected, o_num *count,
                              o_num *searched, size_t binary_at) {
    og_context ctx = {0};
    size_t start = 0, group = 0, previous = 0, column = 0;
    o_num number = 1, skipped = 0;
    o_bool display = og.mode == OG_LINES && !og.quiet, started = 0;
    o_bool json = og.mode == OG_JSON;
    o_bool events = display || json;
    og_pattern *match = og_find(text, 0);
    while (!og.failed && start < text.n) {
        o_bool limited = !og.invert && *count >= og.max;
        if ((limited || (!match && !og.invert)) && !ctx.remaining && !(events && og.passthru))
            break;
        og_row row = og_record(text, start, number);
        size_t end = og_after(row);
        // Beyond the limit rg examines trailing context one row at a
        // time. A new spanning match cannot extend the context window.
        if (limited) {
            og_pattern *extra = og.passthru ? NULL : og_find(row.text, 0);
            if (extra) {
                if (json) {
                    og_json_row(path, row, row.text, extra, 0);
                    *searched = end;
                } else
                    og_render(path, row, row.text, extra);
                ctx.remaining--;
                ++*selected;
            } else
                og_before(&ctx, path, row);
            number++;
            start = end;
            continue;
        }
        size_t *span = match ? pcre2_get_ovector_pointer(match->match) : NULL;
        o_bool found = span && span[0] < end;
        o_bool keep = found != og.invert;
        if (display && binary_at != SIZE_MAX && (keep || ctx.remaining || og.passthru)) {
            // rg inspects the initial 64 KiB and subsequently checks
            // output ranges. A NUL in an unprinted gap is immaterial.
            size_t first = keep && ctx.head ? ctx.head->row.offset : start;
            size_t last = keep && found && span[1] > end ? og_until(text, span[1] - 1) : end;
            if (binary_at >= 65536 && binary_at < first) {
                const unsigned char *nul = memchr(text.p + first, 0, text.n - first);
                binary_at = nul ? (size_t)(nul - text.p) : SIZE_MAX;
            }
            if (binary_at < 65536 || binary_at < last) {
                if (binary_at >= 65536 && keep)
                    og_flush_until(&ctx, path, row, binary_at);
                if (keep && !ctx.head)
                    ++*selected;
                if (*selected)
                    og_binary_notice(path, binary_at);
                break;
            }
        }
        if (display && !started && (keep || og.passthru)) {
            og_begin_output(path);
            started = 1;
        }
        if (!keep) {
            // Inverting a spanning match skips all covered records. Resume
            // the matcher at the first complete record outside this range.
            if (found && span[1] > end)
                end = og_until(text, span[1] - 1);
            do {
                if (events)
                    og_before(&ctx, path, row);
                start = og_after(row);
                number++;
                if (start < end)
                    row = og_record(text, start, number);
            } while (!og.failed && start < end);
            if (found)
                match = ++skipped >= og.max ? NULL : og_find(text, start);
            continue;
        }
        if (!events && (og.quiet || og.mode == OG_FILES || og.mode == OG_WITHOUT)) {
            ++*selected;
            break;
        }
        if (events) {
            // Printing inverted context can reuse PCRE's capture storage.
            o_bool refresh = ctx.head && og.invert && (json || og.column) && match;
            og_flush_before(&ctx, path, row);
            if (refresh)
                match = og_find(text, end);
        }
        if (!found) {
            ++*selected;
            ++*count;
            if (json)
                og_json_row(path, row, row.text, NULL, 0);
            else if (display)
                og_render(path, row, row.text, NULL);
            start = end;
            number++;
            continue;
        }
        if (!previous || previous != start) {
            group = start;
            column = span[0] - start + 1;
        }
        // The last record is not known until all overlapping matches have
        // been located. Save JSON spans before the next match replaces the
        // capture vector. Other output modes need no per-occurrence storage.
        og_spans spans = {0};
        og_rewrite rewrite = {.cursor = start};
        FILE *sub = NULL;
        if (json && !og.quiet) {
            sub = open_memstream(&spans.data, &spans.size);
            if (!sub)
                o_fail("cannot allocate multiline matches");
        } else if (display && og.replacement) {
            rewrite.stream = open_memstream(&rewrite.data, &rewrite.size);
            if (!rewrite.stream)
                o_fail("cannot allocate multiline replacement");
        }
        og_row fragment = row;
        do {
            if (span[0] < rewrite.cursor || span[1] < span[0] || span[1] > text.n) {
                og_error("invalid pattern span");
                break;
            }
            if (span[1] > end) {
                if (*count >= og.max) {
                    // Counts include every occurrence beginning on the
                    // last selected record, even if the next line is cut.
                    ++*count;
                    break;
                }
                end = og_until(text, span[1] - 1);
            }
            if (json) {
                if (sub) {
                    if (spans.hits)
                        fputc(',', sub);
                    og_json_span(sub, text, match, start);
                }
                spans.hits++;
            } else if (rewrite.stream)
                og_rewrite_match(&rewrite, text, match, og.only || og.vimgrep);
            else if (display && (og.only || og.vimgrep))
                og_fragment(path, text, &fragment, group, 0, span[0], span[1]);
            ++*count;
            match = og_next(text, match);
            span = match ? pcre2_get_ovector_pointer(match->match) : NULL;
            if (rewrite.stream && span && span[0] >= end && span[0] < text.n && *count < og.max) {
                size_t adjacent = og_until(text, end);
                if (span[0] < adjacent)
                    end = adjacent;
            }
        } while (span && span[0] < end);
        if (json) {
            if (sub && (ferror(sub) || fclose(sub)))
                o_fail("cannot render multiline matches");
            og_row event = row;
            event.terminated = text.p[end - 1] == og_delimiter();
            event.text.n = end - start - event.terminated;
            og_json_event(path, event, event.text, NULL, 0, &spans);
            free(spans.data);
        } else if (rewrite.stream)
            og_rewrite_finish(&rewrite, path, text, row, end, column);
        previous = end;
        do {
            if (display && !og.only && !og.vimgrep && !og.replacement)
                og_multiline_line(path, row, column);
            ctx.last = number;
            ++*selected;
            start = og_after(row);
            number++;
            if (start < end)
                row = og_record(text, start, number);
        } while (start < end);
        if (span && span[0] < end)
            match = og_find(text, end);
    }
    while (ctx.head)
        og_pop(&ctx);
}

// Unbounded multiline expressions can span the whole input. Buffer only when
// -U is requested, then walk records and match offsets together in one pass.
static void og_multiline(og_reader *input, o_bytes path, o_num *selected, o_num *count, o_num *searched,
                         o_bool *binary, o_num *binary_offset, o_bool discovered, o_bool *excluded) {
    size_t cap = 0, n = 0;
    FILE *f = input->stream;
    unsigned char *data = NULL;
    if (input->encoding > OG_RAW) {
        char *decoded = NULL;
        ssize_t got = og_decode(input, &decoded, &cap, EOF);
        data = (unsigned char *)decoded;
        if (ferror(f))
            og_error("input read failed");
        if (got < 0 || og.failed)
            goto done;
        n = (size_t)got;
    } else {
        while (!feof(f)) {
            if (cap == n) {
                if (cap > PTRDIFF_MAX / 2) {
                    og_error("input too large");
                    goto done;
                }
                cap = cap ? cap * 2 : 65536;
                unsigned char *next = realloc(data, cap);
                if (!next) {
                    og_error("allocation failed");
                    goto done;
                }
                data = next;
            }
            n += fread(data + n, 1, cap - n, f);
            if (ferror(f)) {
                og_error("input read failed");
                goto done;
            }
        }
    }
    if (!n)
        goto done;
    *searched = n;
    if (!og.text && !og.null_data) {
        const unsigned char *nul = memchr(data, 0, n);
        if (nul) {
            *binary = 1;
            *binary_offset = nul - data;
            if (discovered && !og.search_binary) {
                *excluded = 1;
                goto done;
            }
        }
    }
    og_multiline_rows((o_bytes){data, n}, path, selected, count, searched,
                      *binary ? *binary_offset : SIZE_MAX);
    if (*binary && *binary_offset < *searched)
        *searched = *binary_offset;
done:
    free(data);
}

// On regular files, fixed byte strings can skip entire batches of records.
// Streaming inputs retain the ordinary path so interactive pipes never wait
// for a full block. Match coordinates and captures use the regex path too.
static o_bool og_can_filter(FILE *f) {
    if (!og.fixed || og.length != 1 || og.patterns[0].size < 2 || og.casing || og.word || og.full ||
        og.invert || og.multiline || og.quiet || og.only || og.column || og.offset || og.vimgrep ||
        og.heading || og.replacement || og.null_data || og.crlf || og.before || og.after ||
        og.passthru || og.stop || og.limited || (og.mode != OG_LINES && og.mode != OG_COUNT) ||
        memchr(og.patterns[0].text, 0, og.patterns[0].size) ||
        memchr(og.patterns[0].text, '\n', og.patterns[0].size))
        return 0;
    struct stat st;
    return fstat(fileno(f), &st) == 0 && S_ISREG(st.st_mode);
}

#ifdef __x86_64__
// Count rows containing a short literal, including overlapping hits. All
// shifted loads stay inside the input. At least one trailing byte remains
// to close a final unterminated row, even after a full vector of starts.
__attribute__((target("avx512bw,popcnt"))) static o_num
og_count_short(FILE *f, unsigned char *p, size_t cap, o_bytes pattern, o_bool discovered,
               o_bool *excluded) {
    const __m512i first = _mm512_set1_epi8(pattern.p[0]);
    const __m512i second = _mm512_set1_epi8(pattern.p[1]);
    const __m512i third = _mm512_set1_epi8(pattern.n >= 3 ? pattern.p[2] : 0);
    const __m512i fourth = _mm512_set1_epi8(pattern.n >= 4 ? pattern.p[3] : 0);
    const o_bool split_nul = !og.text && (f == stdin || discovered || og.stream_counts);
    o_num rows = 0;
    uint64_t carry = 0;
    size_t kept = 0;
    for (;;) {
        size_t n = kept + fread_unlocked(p + kept, 1, cap - kept, f);
        if (ferror(f)) {
            og_error("input read failed");
            return rows;
        }
        if (discovered && !og.text && !og.search_binary && memchr(p + kept, 0, n - kept)) {
            *excluded = 1;
            return 0;
        }
        size_t i = 0;
        for (; n - i >= 63 + pattern.n; i += 64) {
            __m512i a = _mm512_loadu_si512(p + i);
            uint64_t lf = _mm512_cmpeq_epi8_mask(a, _mm512_set1_epi8('\n'));
            if (split_nul)
                lf |= _mm512_cmpeq_epi8_mask(a, _mm512_setzero_si512());
            uint64_t hits = _mm512_cmpeq_epi8_mask(a, first) &
                            _mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p + i + 1), second);
            if (pattern.n >= 3)
                hits &= _mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p + i + 2), third);
            if (pattern.n >= 4)
                hits &= _mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p + i + 3), fourth);
            // A hit starts a carry, non-LF bytes propagate it and an LF clears
            // it. Hits and LF are disjoint, so a set sum bit at LF means that
            // line matched at least once. Retain overflow across vectors.
            __uint128_t sum = (__uint128_t)hits + ~lf + carry;
            rows += __builtin_popcountll((uint64_t)sum & lf);
            carry = sum >> 64;
        }
        if (feof(f)) {
            for (; i < n; ++i) {
                if (p[i] == '\n' || (split_nul && p[i] == 0)) {
                    rows += carry;
                    carry = 0;
                } else if (!carry && n - i >= pattern.n &&
                           !memcmp(p + i, pattern.p, pattern.n)) {
                    carry = 1;
                }
            }
            return rows + carry;
        }
        // Only the untested starts and the open row's carry cross a read
        // boundary. Even a multi-gigabyte row needs no extra storage.
        kept = n - i;
        memmove(p, p + i, kept);
    }
}

// Scan 64 possible starts and their line breaks together. The shifted load
// needs one extra byte. The caller checks the full literal, including tails.
__attribute__((target("avx512bw,popcnt"))) static size_t
og_numbered_candidate(const unsigned char *p, size_t n, o_bytes pattern, o_num *number) {
    __m512i first = _mm512_set1_epi8(pattern.p[0]);
    __m512i second = _mm512_set1_epi8(pattern.p[1]);
    size_t i = 0, lines = 0;
    for (; n - i >= 65; i += 64) {
        __m512i a = _mm512_loadu_si512(p + i);
        __m512i b = _mm512_loadu_si512(p + i + 1);
        uint64_t hits = _mm512_cmpeq_epi8_mask(a, first) & _mm512_cmpeq_epi8_mask(b, second);
        uint64_t lf = _mm512_cmpeq_epi8_mask(a, _mm512_set1_epi8('\n'));
        if (hits) {
            // Count only delimiters preceding the earliest candidate.
            lines += __builtin_popcountll(lf & ((hits & -hits) - 1));
            i += __builtin_ctzll(hits);
            break;
        }
        lines += __builtin_popcountll(lf);
    }
    *number = o_sat_add(*number, lines);
    return i;
}
#endif

// A u64 in decimal plus ':'. Reserve this even before the first row so
// short, consecutive matches can always use the consumed space to their left.
enum { OG_PREFIX_SPACE = 21 };

static void og_plain_line(unsigned char *start, unsigned char *tail, o_bool terminated,
                          o_num number) {
    if (og.number) {
        *--start = ':';
        do {
            *--start = '0' + number % 10;
            number /= 10;
        } while (number);
    }
    // Include the original LF in the write, supplying one only at EOF.
    o_put_bytes((o_bytes){start, (size_t)(tail - start) + terminated}, !terminated);
}

static void og_filter(FILE *f, o_bytes path, o_num *count, o_bool discovered, o_bool *excluded) {
    const o_bytes pattern = {og.patterns[0].text, og.patterns[0].size};
    const o_bool display = og.mode == OG_LINES;
    const o_bool plain = !og.filename && !og.match_sep.p && !og.trim && !og.columns;
#ifdef __x86_64__
    const o_bool numbered = display && og.number;
    const o_bool wide = __builtin_cpu_supports("avx512bw") && __builtin_cpu_supports("popcnt");
    const o_bool use_avx512 = numbered && wide;
    const o_bool use_avx2 = __builtin_cpu_supports("avx2") && __builtin_cpu_supports("popcnt");
#endif
    size_t cap = 65536, kept = 0;
    unsigned char *storage = malloc(OG_PREFIX_SPACE + cap);
    o_num number = 0, offset = 0, binary_offset = 0;
    o_bool binary = 0;
    if (!storage) {
        og_error("allocation failed");
        return;
    }
    // We already buffer complete blocks. Avoid a second stdio buffer and
    // the copies it incurs when a retained row makes a read uneven.
    (void)setvbuf(f, NULL, _IONBF, 0);
#ifdef __x86_64__
    if (!display && pattern.n <= 4 && wide) {
        *count += og_count_short(f, storage, cap, pattern, discovered, excluded);
        goto done;
    }
#endif
    for (;;) {
        unsigned char *buf = storage + OG_PREFIX_SPACE;
        size_t n = kept + fread_unlocked(buf + kept, 1, cap - kept, f);
        if (ferror(f)) {
            og_error("input read failed");
            break;
        }
        // Explicit files follow rg's mapped-file count semantics. On stdin
        // a detected NUL acts as a record boundary even for regular input.
        if (!og.text && (display || f == stdin || discovered || og.stream_counts)) {
            unsigned char *nul = memchr(buf + kept, 0, n - kept);
            if (nul && discovered && !og.search_binary) {
                *excluded = 1;
                if (display && *count)
                    og_binary_message(path, offset + (nul - buf), 1);
                if (!display)
                    *count = 0;
                goto done;
            }
            while (nul) {
                if (!binary)
                    binary_offset = offset + (nul - buf);
                binary = 1;
                *nul++ = '\n';
                nul = memchr(nul, 0, (size_t)(buf + n - nul));
            }
        }
        unsigned char *lf = memrchr(buf, '\n', n);
        // Keep the final partial line until a terminator or EOF is observed.
        unsigned char *end = feof(f) ? buf + n : lf ? lf + 1 : buf;
        for (unsigned char *p = buf; p < end;) {
            size_t skip = 0;
#ifdef __x86_64__
            if (use_avx512)
                skip = og_numbered_candidate(p, (size_t)(end - p), pattern, &number);
            else if (use_avx2)
                skip = o_candidate(p, (size_t)(end - p), pattern, numbered ? &number : NULL);
#endif
            unsigned char *pos = p + skip;
            unsigned char *nl = memchr(pos, '\n', (size_t)(end - pos));
            unsigned char *tail = nl ? nl : end;
            number++;
            if (o_contains((o_bytes){pos, (size_t)(tail - pos)}, pattern)) {
                ++*count;
                if (display) {
                    if (binary) {
                        og_binary_notice(path, binary_offset);
                        goto done;
                    }
                    unsigned char *prev = skip ? memrchr(p, '\n', skip) : NULL;
                    unsigned char *start = prev ? prev + 1 : p;
                    if (plain)
                        og_plain_line(start, tail, nl != NULL, number);
                    else {
                        o_bytes text = {start, (size_t)(tail - start)};
                        og_prefix(path, number, 0, 0, ':');
                        og_display(text, nl != NULL, 0, NULL, text);
                        og_end(nl != NULL);
                    }
                }
            }
            p = nl ? nl + 1 : end;
        }
        if (feof(f))
            break;
        kept = (size_t)(buf + n - end);
        offset += end - buf;
        if (kept && end != buf)
            memmove(buf, end, kept);
        if (kept == cap) {
            if (cap > (PTRDIFF_MAX - OG_PREFIX_SPACE) / 2) {
                og_error("line too large");
                break;
            }
            cap *= 2;
            unsigned char *next = realloc(storage, OG_PREFIX_SPACE + cap);
            if (!next) {
                og_error("allocation failed");
                break;
            }
            storage = next;
        }
    }
done:
    free(storage);
}

// Open the original path. Tree traversal may use a different separator
// for display, which must never change the path passed to the filesystem.
static o_num og_search_source(o_bytes source, o_bytes path, o_bool discovered) {
    if (!og.initialized)
        return og_error("call search_init first");
    if (!og.max || (og.quiet && og.hit && og.mode != OG_JSON))
        return 1;
    FILE *f = og_open(source);
    if (!f)
        return 2;
    if (f == stdin)
        path = O_BYTES("<stdin>");
    o_num start_time = og.mode == OG_JSON ? og_time_ns() : 0;
    o_bool prior_error = og.failed;
    og.failed = 0;
    char *buf = NULL;
    size_t cap = 0;
    o_num count = 0, selected = 0, offset = 0, number = 0;
    og_context ctx = {0};
    o_bool displaying = og.mode == OG_LINES && !og.quiet;
    o_bool binary = 0, started = 0, excluded = 0;
    o_num binary_offset = 0;
    size_t unread = 0;
    unsigned char *data = NULL;
    o_num last_selected = 0;
    o_bool json = og.mode == OG_JSON;
    og_reader input = {f, og.encoding, EOF};
    o_bool filtered = og.encoding <= OG_RAW && og_can_filter(f);
    if (filtered && og.encoding == OG_AUTO) {
        // Do not activate stdio buffering on the direct block path.
        // Potential BOMs go through the same decoder as regular streams.
        unsigned char first;
        off_t pos = f == stdin ? ftello(f) : 0;
        if (pos < 0 || pread(fileno(f), &first, 1, pos) != 1 ||
            first == 0xef || first == 0xfe || first == 0xff)
            filtered = 0;
    }
    if (!filtered && og.encoding != OG_RAW)
        og_detect_bom(&input);
    // Unlike explicit operands, directory inputs default to skipping
    // binary files. Probe before displaying a match or taking an early
    // exit. Never classify a UTF-16 stream by its raw code-unit bytes.
    o_bool check_binary = discovered && !og.search_binary && !og.text && !og.null_data;
    if ((discovered || (displaying && f != stdin)) && !filtered && !og.multiline &&
        !og.text && !og.null_data &&
        input.encoding != OG_UTF16LE && input.encoding != OG_UTF16BE &&
        (og.quiet || og.limited || og.stop || (og.mode != OG_COUNT && og.mode != OG_OCCURRENCES))) {
        unsigned char probe[65536];
        ssize_t got = pread(fileno(f), probe, sizeof probe, 0);
        unsigned char *nul = got > 0 ? memchr(probe, 0, (size_t)got) : NULL;
        if (nul) {
            binary = 1;
            binary_offset = nul - probe;
            excluded = check_binary;
        }
    }
    if (filtered) {
        og_filter(f, path, &count, discovered, &excluded);
        selected = count;
    } else if (og.multiline && !og.failed)
        og_multiline(&input, path, &selected, &count, &offset, &binary, &binary_offset,
                     discovered, &excluded);
    while (!og.failed && !og.multiline && !filtered && !excluded &&
           (selected < og.max || ctx.remaining || ((displaying || json) && og.passthru))) {
        if (!unread) {
            ssize_t got = input.encoding <= OG_RAW ? getdelim(&buf, &cap, og_delimiter(), f)
                                                    : og_decode(&input, &buf, &cap, og_delimiter());
            if (got < 0) {
                if (!og.failed && (ferror(f) || !feof(f)))
                    og_error("input read failed");
                break;
            }
            unread = (size_t)got;
            data = (unsigned char *)buf;
        }
        size_t n = unread;
        // rg treats detected NULs as a one-byte line break
        // and reports the first offset. -a and --null-data keep raw bytes.
        if (!og.null_data && !og.text &&
            (discovered || og.stream_counts || f == stdin ||
             (og.mode != OG_COUNT && og.mode != OG_OCCURRENCES))) {
            unsigned char *nul = memchr(data, 0, n);
            if (nul) {
                n = (size_t)(nul - data) + 1;
                if (!binary)
                    binary_offset = offset + n - 1;
                binary = 1;
                if (discovered && !og.search_binary) {
                    excluded = 1;
                    if (displaying && selected)
                        og_binary_message(path, binary_offset, 1);
                    if (!displaying && !json)
                        selected = 0;
                    break;
                }
                *nul = '\n';
            }
        }
        o_bool terminated = data[n - 1] == og_delimiter();
        o_bytes text = {data, n - terminated};
        data += n;
        unread -= n;
        o_bytes line = text;
        if (og.crlf && terminated && line.n && line.p[line.n - 1] == '\r')
            line.n--;
        number++;
        og_row row = {text, number, offset, terminated};
        o_bool trailing = selected >= og.max && ctx.remaining && !og.passthru;
        // A later binary marker changes --files-without-match status for
        // a discovered file, but a second regex hit cannot change it.
        o_bool scan = (selected < og.max || trailing) && !(og.mode == OG_WITHOUT && selected);
        og_pattern *match = scan ? og_find(line, 0) : NULL;
        if (og.failed)
            break;
        o_bool keep = scan && ((match != NULL) != og.invert);
        if (!keep && og.stop && selected) {
            if (json && (og.passthru || ctx.remaining))
                og_context_line(path, row);
            offset += n;
            break;
        }
        if (!started && displaying && !binary && (og.passthru || keep)) {
            og_begin_output(path);
            started = 1;
        }
        if (keep) {
            selected++;
            if (json) {
                last_selected = offset + n;
                if (trailing)
                    ctx.remaining--;
                else
                    og_flush_before(&ctx, path, row);
                og_json_row(path, row, line, match, 0);
            } else if (og.quiet || og.mode == OG_FILES || (og.mode == OG_WITHOUT && !check_binary))
                break;
            if (displaying) {
                if (binary) {
                    og_binary_notice(path, binary_offset);
                    break;
                }
                if (trailing)
                    ctx.remaining--;
                else
                    og_flush_before(&ctx, path, row);
                og_render(path, row, line, match);
            }
            count += og.mode == OG_OCCURRENCES ? og_occurrences(row, line, match) : 1;
        } else if ((displaying && !binary) || json)
            og_before(&ctx, path, row);
        if (og.failed)
            break;
        offset += n;
    }
    while (ctx.head)
        og_pop(&ctx);
    free(buf);
    if (f != stdin)
        fclose(f);
    if (json) {
        // On a match limit rg excludes trailing context, unless it hit
        // EOF before filling the requested context window.
        o_bool limited = !og.multiline && selected >= og.max && !og.passthru && !ctx.remaining;
        o_num searched = limited ? last_selected : offset;
        og_json_end(path, start_time, searched, selected, binary, binary_offset);
    }
    o_bool hit = og.mode == OG_WITHOUT ? !selected : selected != 0;
    o_num status = og.failed ? 2 : hit ? 0 : 1;
    if (!og.failed && !og.quiet && !excluded) {
        if ((og.mode == OG_FILES || og.mode == OG_WITHOUT) && hit)
            og_path(path, '\n');
        if ((og.mode == OG_COUNT || og.mode == OG_OCCURRENCES) && (count || og.include_zero)) {
            if (og.filename)
                og_path(path, ':');
            o_put_num(count, 0);
            putchar_unlocked(og_delimiter());
        }
    }
    og.hit |= status == 0;
    og.failed |= prior_error;
    return status;
}

static o_num o_search_file_as(o_bytes source, o_bytes path) { return og_search_source(source, path, 0); }
static o_num o_search_file(o_bytes path) { return o_search_file_as(path, path); }

static o_num o_search_finish(void) {
    if (og.mode == OG_JSON && og.initialized && og.max && og.start) {
        fputs("{\"type\":\"summary\",\"data\":{\"elapsed_total\":", stdout);
        og_json_time(og_time_ns() - og.start);
        fputs(",\"stats\":", stdout);
        og_json_stats(og.total);
        fputs("}}\n", stdout);
    }
    o_num status = og.quiet && og.hit ? 0 : og.failed ? 2 : og.hit ? 0 : 1;
    for (size_t i = 0; i < og.length; i++) {
        og_pattern *p = &og.patterns[i];
        free(p->text);
        pcre2_match_data_free(p->match);
        pcre2_code_free(p->code);
    }
    pcre2_match_data_free(og.grapheme.match);
    pcre2_code_free(og.grapheme.code);
    free((void *)og.group_sep.p);
    free((void *)og.match_sep.p);
    free((void *)og.context_sep.p);
    free(og.replacement);
    free(og.patterns);
    memset(&og, 0, sizeof og);
    return status;
}
