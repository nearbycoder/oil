// Independent pattern/action engine for the oawk Oil frontend. No shell,
// generated C expressions or external interpreter. Programs are parsed once.
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <locale.h>
#include <math.h>
#include <regex.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <wchar.h>
#include <wctype.h>
#ifdef __SSE2__
#include <emmintrin.h>
#endif

typedef struct aw_block {
    struct aw_block *prev;
    size_t left;
    unsigned char data[];
} aw_block;
typedef struct {
    const char *text;
    union {
        double number;
        size_t len; // AW_SPAN only, internal to the record's field table.
    };
    enum { AW_EMPTY, AW_STRING, AW_NUM, AW_INPUT, AW_SPAN, AW_MISSING } kind;
} aw_value;
typedef struct aw_var {
    const char *name;
    aw_value value;
    struct aw_var *next, *bucket, *items, *sibling, *owner;
    aw_block *entries;
    size_t size;
    enum { AW_UNTYPED, AW_SCALAR, AW_MAP } role;
    int indexed;
    unsigned level;
} aw_var;
typedef struct aw_node {
    int op;
    const char *word;
    union {
        double number;
        size_t index;
    };
    struct aw_node *a, *b, *c, *body, *next;
    aw_var *var;
    regex_t *pattern;
    struct aw_node *release;
    int active;
} aw_node;
typedef struct {
    char *source;
    regex_t regex;
} aw_regex_cache;
typedef struct {
    double *dest;
    size_t column; // SIZE_MAX for a constant operand.
    double constant;
    int op;
} aw_update;

enum {
    AW_WORD = 256,
    AW_LITERAL,
    AW_NUMBER,
    AW_PRINT,
    AW_LIST,
    AW_RULE,
    AW_BEGIN,
    AW_END,
    AW_BEGINFILE,
    AW_ENDFILE,
    AW_INC,
    AW_DEC,
    AW_NEG,
    AW_POS,
    AW_PREINC,
    AW_PREDEC,
    AW_SET,
    AW_SETSUB,
    AW_SETMUL,
    AW_SETDIV,
    AW_SETMOD,
    AW_SETPOW,
    AW_EQ,
    AW_NE,
    AW_GE,
    AW_LE,
    AW_AND,
    AW_OR,
    AW_NMATCH,
    AW_REGEX,
    AW_IF,
    AW_NEXT,
    AW_NEXTFILE,
    AW_EXIT,
    AW_CONCAT,
    AW_ARRAY,
    AW_IN,
    AW_DELETE,
    AW_FORIN,
    AW_LOOP,
    AW_DO,
    AW_BREAK,
    AW_CONTINUE,
    AW_CALL,
    AW_PRINTF
};
enum { AW_PHASES = AW_ENDFILE - AW_RULE + 1, AW_BLOCK_SIZE = 4096 };
static struct {
    aw_block *code, *temp, *saved;
    aw_node *rules[AW_PHASES], *regexes;
    aw_update *updates;
    size_t update_count;
    aw_var *buckets[1021];
    int skipping, done, exit_status;
    int parsing, loop_depth, jump;
    int phase, has_beginfile, stdin_used, csv, literal_args;
    locale_t ctype, previous_locale;
    int multibyte, bytes_only, nondecimal;
    aw_var *vars, *fs, *ofs, *ors, *rs, *rt, *nr, *fnr, *nf, *filename;
    aw_var *convfmt, *ofmt, *subsep;
    aw_var *argc, *argv, *argind, *procinfo;
    const char *cursor, *word;
    double number;
    int token, depth, error, ready, reads;
    jmp_buf abort;
    char *program, *line, *chunk;
    size_t program_len;
    size_t line_cap, fields_cap, count;
    aw_value *fields;
    const char *unsplit;
    char separator;
    FILE *file;
    aw_regex_cache sep, dynamic;
    regex_t record_sep;
    int has_record_sep;
} aw;

static _Noreturn void aw_fail(const char *reason) {
    fprintf(stderr, "oawk: %s\n", reason);
    aw.error = aw.parsing ? 1 : 2;
    longjmp(aw.abort, 1);
}
static void *aw_resize(void *old, size_t n) {
    void *p = realloc(old, n);
    if (!p)
        aw_fail("out of memory");
    return p;
}
// The code arena outlives every input stream. The scratch arena is recycled
// between records. Variables copy assigned strings into their own storage.
static void *aw_alloc(aw_block **pool, size_t n) {
    if (n > PTRDIFF_MAX - 8192)
        aw_fail("value too large");
    n = (n + 7) & ~(size_t)7;
    if (!*pool || (*pool)->left < n) {
        size_t cap = n > AW_BLOCK_SIZE ? n : AW_BLOCK_SIZE;
        aw_block *p = aw_resize(NULL, sizeof(*p) + cap);
        p->prev = *pool;
        p->left = cap;
        *pool = p;
    }
    (*pool)->left -= n;
    return (*pool)->data + (*pool)->left;
}
static void aw_clear(aw_block **pool) {
    while (*pool) {
        aw_block *p = *pool;
        *pool = p->prev;
        free(p);
    }
}
// Reuse the first 4 KiB of one block between records.
static void aw_reset(aw_block **pool) {
    if (!*pool)
        return;
    aw_clear(&(*pool)->prev);
    (*pool)->left = AW_BLOCK_SIZE;
}
// Loop iterations can create many transient strings in a single record.
// Field storage in aw.saved survives rewinding the expression scratch arena.
static void aw_rewind(aw_block *mark, size_t left) {
    while (aw.temp != mark) {
        aw_block *p = aw.temp;
        aw.temp = p->prev;
        free(p);
    }
    if (mark)
        mark->left = left;
}
static char *aw_copy(aw_block **pool, const char *s, size_t n) {
    char *buf = aw_alloc(pool, n + 1);
    memcpy(buf, s, n);
    buf[n] = 0;
    return buf;
}
static char *aw_arg(o_bytes value) {
    if (value.n >= PTRDIFF_MAX || memchr(value.p, 0, value.n))
        aw_fail("invalid argument");
    return aw_copy(&aw.code, (const char *)value.p, value.n);
}
static char *aw_unescape(char *s, int regex) {
    char *out = s;
    for (char *p = s; *p; p++) {
        if (*p == '\\' && p[1]) {
            p++;
            switch (*p) {
            case 'a':
                *out++ = '\a';
                break;
            case 'n':
                *out++ = '\n';
                break;
            case 'r':
                *out++ = '\r';
                break;
            case 't':
                *out++ = '\t';
                break;
            case 'b':
                *out++ = '\b';
                break;
            case 'f':
                *out++ = '\f';
                break;
            case 'v':
                *out++ = '\v';
                break;
            default:
                // Retain ERE operators such as \. and \\ in regex literals.
                if (regex && *p != '/')
                    *out++ = '\\';
                // GNU awk uses \y for a word boundary and \b for backspace.
                *out++ = regex && *p == 'y' ? 'b' : *p;
            }
        } else
            *out++ = *p;
    }
    *out = 0;
    return s;
}
static aw_value aw_num(double n) { return (aw_value){.number = n, .kind = AW_NUM}; }
static aw_value aw_str(const char *s) { return (aw_value){.text = s, .kind = AW_STRING}; }
static aw_value aw_input(const char *s) { return (aw_value){.text = s, .kind = AW_INPUT}; }
// In a multibyte locale awk positions count characters. Regex and field
// storage still use byte spans. Invalid or incomplete sequences consume
// one byte, including during zero-length regex matches.
static size_t aw_char_size(const char *s, size_t len) {
    if (!aw.multibyte || (unsigned char)*s < 128)
        return 1;
    mbstate_t state = {0};
    size_t n = mbrlen(s, len, &state);
    return n > len || !n ? 1 : n;
}
static size_t aw_char_count(const char *s, size_t len) {
    if (!aw.multibyte)
        return len;
    size_t count = 0;
    for (size_t i = 0; i < len; i += aw_char_size(s + i, len - i))
        count++;
    return count;
}
static size_t aw_byte_offset(const char *s, size_t len, size_t count) {
    if (!aw.multibyte || count >= len)
        return count < len ? count : len;
    size_t pos = 0;
    while (pos < len && count--)
        pos += aw_char_size(s + pos, len - pos);
    return pos;
}
// strtod alone accepts hexadecimal input and arbitrary NaN spellings.
// GNU awk normally reads decimal data and only signed, exact inf/nan
// tokens. Program constants and -n input may also use octal or hex.
static double aw_number(const char *s, char **end, int nondecimal) {
    const char *p = s;
    while (isspace((unsigned char)*p))
        p++;
    int sign = *p == '+' || *p == '-';
    const char *q = p + sign;
    if (isalpha((unsigned char)*q)) {
        if (sign && (!strncasecmp(q, "inf", 3) || !strncasecmp(q, "nan", 3)) &&
            !q[3 + strspn(q + 3, " \n\t\r\v\f")])
            return strtod(s, end);
    } else if (nondecimal || *q != '0' || (q[1] != 'x' && q[1] != 'X')) {
        if (nondecimal && *p == '0' && p[1] >= '0' && p[1] <= '7') {
            const char *last = p + strspn(p, "01234567");
            if (!*last || !strchr("89.eE", *last)) {
                double value = 0;
                while (p != last)
                    value = value * 8 + (*p++ - '0');
                if (end)
                    *end = (char *)last;
                return value;
            }
        }
        return strtod(s, end);
    }
    if (end)
        *end = (char *)s;
    return 0;
}
static double aw_double(aw_value v) {
    return v.text ? aw_number(v.text, NULL, aw.nondecimal) : v.number;
}
static const char *aw_nonfinite(double value, int upper) {
    if (isnan(value))
        return signbit(value) ? (upper ? "-NAN" : "-nan") : (upper ? "+NAN" : "+nan");
    return signbit(value) ? (upper ? "-INF" : "-inf") : (upper ? "+INF" : "+inf");
}
static const char *aw_format_number(aw_value v, aw_var *format) {
    if (v.text)
        return v.text;
    if (v.kind == AW_EMPTY)
        return "";
    const char *fmt = format && format->value.text ? format->value.text : "%.6g";
    if (!isfinite(v.number))
        return aw_nonfinite(v.number, 0);
    if (trunc(v.number) == v.number)
        fmt = "%.0f";
    // Only a single bounded floating conversion may reach snprintf.
    if (*fmt != '%') aw_fail("invalid numeric format");
    const char *p = fmt + 1;
    p += strspn(p, "-+ #0");
    for (int part = 0; part < 2; part++) {
        unsigned width = 0;
        while (isdigit((unsigned char)*p)) {
            width = width * 10 + (*p++ - '0');
            if (width > 1024) aw_fail("numeric format too wide");
        }
        if (part || *p != '.') break;
        p++;
    }
    if (!*p || !strchr("fFeEgG", *p) || p[1]) aw_fail("invalid numeric format");
    char s[1400];
    int len = snprintf(s, sizeof(s), fmt, v.number == 0 ? 0 : v.number);
    if (len < 0 || (size_t)len >= sizeof(s))
        aw_fail("invalid numeric format");
    return aw_copy(&aw.temp, s, (size_t)len);
}
static const char *aw_text(aw_value v) { return v.text ? v.text : aw_format_number(v, aw.convfmt); }
static aw_var *aw_lookup(const char *name) {
    for (aw_var *v = aw.vars; v; v = v->next)
        if (!strcmp(name, v->name))
            return v;
    aw_var *v = aw_alloc(&aw.code, sizeof(*v));
    *v = (aw_var){.name = name, .next = aw.vars};
    aw.vars = v;
    return v;
}
static void aw_record_separator(const char *rs) {
    if (aw.has_record_sep) {
        regfree(&aw.record_sep);
        aw.has_record_sep = 0;
    }
    if (*rs && rs[1]) {
        if (regcomp(&aw.record_sep, rs, REG_EXTENDED))
            aw_fail("invalid record separator");
        aw.has_record_sep = 1;
    }
}
static aw_var *aw_scalar(aw_var *v) {
    if (v->role == AW_MAP)
        aw_fail("cannot use an array as a scalar");
    v->role = AW_SCALAR;
    return v;
}
static aw_var *aw_array(aw_var *v) {
    if (v->role == AW_SCALAR)
        aw_fail("cannot use a scalar as an array");
    v->role = AW_MAP;
    return v;
}
static void aw_scan_fields(size_t through);
static void aw_set(aw_var *v, aw_value value) {
    aw_scalar(v);
    if (v == aw.nf && aw.unsplit)
        aw_scan_fields(SIZE_MAX);
    if (v == aw.rs && aw.ready && !aw.csv)
        aw_record_separator(aw_text(value));
    if (value.text) {
        value.text = strdup(value.text);
        if (!value.text)
            aw_fail("out of memory");
    }
    if (v->value.text)
        free((void *)v->value.text);
    v->value = value;
}
static void aw_defaults(void) {
    if (aw.fs)
        return;
    aw.ofmt = aw_lookup("OFMT");
    aw.convfmt = aw_lookup("CONVFMT");
    aw.subsep = aw_lookup("SUBSEP");
    aw_set(aw.ofmt, aw_str("%.6g"));
    aw_set(aw.convfmt, aw_str("%.6g"));
    aw_set(aw.subsep, aw_str("\034"));
    aw.fs = aw_lookup("FS");
    aw_set(aw.fs, aw_str(" "));
    aw.ofs = aw_lookup("OFS");
    aw_set(aw.ofs, aw_str(" "));
    aw.ors = aw_lookup("ORS");
    aw_set(aw.ors, aw_str("\n"));
    aw.rs = aw_lookup("RS");
    aw_set(aw.rs, aw_str("\n"));
    aw.rt = aw_lookup("RT");
    aw_set(aw.rt, aw_str(""));
    aw.nr = aw_lookup("NR");
    aw.fnr = aw_lookup("FNR");
    aw.nf = aw_lookup("NF");
    aw.filename = aw_scalar(aw_lookup("FILENAME"));
    aw.argc = aw_lookup("ARGC");
    aw.argv = aw_lookup("ARGV");
    aw.argind = aw_lookup("ARGIND");
    aw_set(aw.argind, aw_num(0));
    aw_set(aw.nr, aw_num(0));
    aw_set(aw.fnr, aw_num(0));
    aw_set(aw.nf, aw_num(0));
}
static int aw_assignment(char *s) {
    char *p = s;
    if (!isalpha((unsigned char)*p) && *p != '_')
        return 0;
    while (isalnum((unsigned char)*p) || *p == '_')
        p++;
    if (*p != '=')
        return 0;
    *p = 0;
    aw_set(aw_lookup(s), aw_input(aw_unescape(p + 1, 0)));
    return 1;
}
static void aw_release_regex(aw_regex_cache *cache) {
    if (cache->source) {
        regfree(&cache->regex);
        free(cache->source);
        cache->source = NULL;
    }
}
static regex_t *aw_compile(aw_regex_cache *cache, const char *source) {
    if (!cache->source || strcmp(cache->source, source)) {
        aw_release_regex(cache);
        const char *pattern = strchr(source, '\\')
                                  ? aw_unescape(aw_copy(&aw.temp, source, strlen(source)), 1)
                                  : source;
        if (regcomp(&cache->regex, pattern, REG_EXTENDED))
            aw_fail("invalid regex");
        cache->source = strdup(source);
        if (!cache->source) {
            regfree(&cache->regex);
            aw_fail("out of memory");
        }
    }
    return &cache->regex;
}
// Use a known input length to avoid measuring the suffix on every match.
static int aw_search(regex_t *rx, const char *s, size_t len, size_t pos, int flags, regmatch_t *m) {
    if (len > INT_MAX)
        aw_fail("regex input too long");
#ifdef REG_STARTEND
    m->rm_so = pos;
    m->rm_eo = len;
    int status = regexec(rx, s, 1, m, flags | REG_STARTEND);
#else
    int status = regexec(rx, s + pos, 1, m, flags);
    if (!status) {
        m->rm_so += pos;
        m->rm_eo += pos;
    }
#endif
    if (status && status != REG_NOMATCH)
        aw_fail("regex search failed");
    return !status;
}
static void aw_grow_fields(void) {
    if (aw.fields_cap > PTRDIFF_MAX / sizeof(*aw.fields) / 2)
        aw_fail("too many fields");
    aw.fields_cap = aw.fields_cap ? aw.fields_cap * 2 : 32;
    aw.fields = aw_resize(aw.fields, aw.fields_cap * sizeof(*aw.fields));
}
static void aw_field(aw_value value) {
    if (aw.count == aw.fields_cap)
        aw_grow_fields();
    aw.fields[aw.count++] = value;
}

static void aw_next(void) {
    const char *p = aw.cursor;
    for (;;) {
        p += strspn(p, " \t\r");
        if (*p == '#')
            p += strcspn(p, "\n");
        if (*p != '\\' || p[1] != '\n')
            break;
        p += 2;
    }
    const char *s = p;
    unsigned char c = *p;
    if (!c) {
        aw.token = 0;
        aw.word = "";
        aw.cursor = p;
        return;
    }
    if (isalpha(c) || c == '_') {
        while (isalnum((unsigned char)*p) || *p == '_')
            p++;
        aw.token = AW_WORD;
        aw.word = aw_copy(&aw.code, s, p - s);
    } else if (isdigit(c) || (c == '.' && isdigit((unsigned char)p[1]))) {
        char *end;
        aw.number = aw_number(p, &end, 1);
        p = end;
        aw.token = AW_NUMBER;
        aw.word = "";
    } else if (c == '"') {
        s = ++p;
        while (*p && *p != '"') {
            if (*p == '\\' && p[1])
                p++;
            if (*p == '\n')
                aw_fail("unterminated string");
            p++;
        }
        if (!*p)
            aw_fail("unterminated string");
        aw.token = AW_LITERAL;
        aw.word = aw_unescape(aw_copy(&aw.code, s, p - s), 0);
        p++;
    } else {
        aw.token = c == '\n' ? ';' : c;
        p++;
        if (c == '+' && *p == '+') {
            aw.token = AW_INC;
            p++;
        } else if (c == '-' && *p == '-') {
            aw.token = AW_DEC;
            p++;
        } else if (*p == '=' && strchr("=!<>", c)) {
            aw.token = c == '=' ? AW_EQ : c == '!' ? AW_NE : c == '<' ? AW_LE : AW_GE;
            p++;
        } else if (c == '!' && *p == '~') {
            aw.token = AW_NMATCH;
            p++;
        } else if ((c == '&' || c == '|') && c == *p) {
            aw.token = c == '&' ? AW_AND : AW_OR;
            p++;
        } else if (*p == '=' && strchr("+-*/%^", c)) {
            const char *ops = "+-*/%^";
            aw.token = AW_SET + (strchr(ops, c) - ops);
            p++;
        }
        aw.word = "";
    }
    aw.cursor = p;
}
static int aw_take(int t) {
    if (aw.token != t)
        return 0;
    aw_next();
    return 1;
}
static void aw_need(int t) {
    if (!aw_take(t))
        aw_fail("unexpected token");
}
static int aw_keyword(const char *word) { return aw.token == AW_WORD && !strcmp(aw.word, word); }
static aw_node *aw_new(int op) {
    aw_node *n = aw_alloc(&aw.code, sizeof(*n));
    *n = (aw_node){.op = op};
    return n;
}
static int aw_precedence(int op) {
    if (op == '=' || (op >= AW_SET && op <= AW_SETPOW))
        return 1;
    if (op == '?')
        return 2;
    if (op == AW_OR)
        return 3;
    if (op == AW_AND)
        return 4;
    if (op == '~' || op == AW_NMATCH)
        return 5;
    if (op == '<' || op == '>' || (op >= AW_EQ && op <= AW_LE))
        return 6;
    if (op == AW_WORD || op == AW_LITERAL || op == AW_NUMBER || op == '$' || op == '(')
        return 7;
    if (op == '+' || op == '-')
        return 8;
    if (op == '*' || op == '/' || op == '%')
        return 9;
    if (op == '^')
        return 11;
    return 0;
}
static aw_node *aw_pattern(void) {
    aw_node *n = aw_new(AW_REGEX);
    const char *p = aw.cursor;
    const char *bracket = NULL;
    while (*p && (*p != '/' || bracket)) {
        if (*p == '\\' && p[1]) {
            p++;
        } else if (!bracket && *p == '[') {
            bracket = p + 1 + (p[1] == '^');
        } else if (bracket && *p == '[' && p[1] == ':') {
            const char *end = strstr(p + 2, ":]");
            if (!end || memchr(p, '\n', end - p))
                aw_fail("invalid character class");
            p = end + 1;
        } else if (bracket && *p == ']' && p != bracket)
            bracket = NULL;
        if (*p == '\n')
            aw_fail("unterminated regex");
        p++;
    }
    if (!*p)
        aw_fail("unterminated regex");
    n->word = aw_unescape(aw_copy(&aw.code, aw.cursor, p - aw.cursor), 1);
    n->pattern = aw_alloc(&aw.code, sizeof(regex_t));
    if (regcomp(n->pattern, n->word, REG_EXTENDED))
        aw_fail("invalid regex");
    n->release = aw.regexes;
    aw.regexes = n;
    aw.cursor = p + 1;
    aw_next();
    return n;
}
static aw_node *aw_expr(int min);
enum { AW_ARRAY_DEPTH = 64 };
// Commas join a single key with SUBSEP, whereas each subsequent pair of
// brackets addresses an independent nested array.
static void aw_subscripts(aw_node *n) {
    aw_node **key = &n->a;
    while (aw_take('[')) {
        n->op = AW_ARRAY;
        if (++n->index > AW_ARRAY_DEPTH)
            aw_fail("too many array dimensions");
        *key = aw_expr(1);
        while (aw_take(',')) {
            aw_node *part = aw_new(AW_CONCAT), *pair = aw_new(AW_CONCAT);
            part->a = *key;
            part->b = aw_new(AW_WORD);
            part->b->var = aw.subsep;
            pair->a = part;
            pair->b = aw_expr(1);
            *key = pair;
        }
        aw_need(']');
        key = &(*key)->next;
    }
}
static aw_node *aw_expr(int min) {
    if (++aw.depth > 80)
        aw_fail("expression too deep");
    aw_node *n = aw_new(aw.token);
    n->word = aw.word;
    if (aw.token == '/' || aw.token == AW_SETDIV) {
        if (aw.token == AW_SETDIV)
            aw.cursor--; // A leading /= starts a regex here, e.g. /=+/.
        n = aw_pattern();
    } else if (aw_take('!'))
        n->a = aw_expr(10);
    else if (aw.token == AW_WORD) {
        if (aw_keyword("break") || aw_keyword("continue") || aw_keyword("while") ||
            aw_keyword("do") || aw_keyword("for"))
            aw_fail("expected expression");
        n->var = aw_lookup(n->word);
        aw_next();
        if (aw.token == '[') {
            aw_subscripts(n);
        } else if (aw.token == '(' || !strcmp(n->word, "length")) {
            n->op = AW_CALL;
            n->var = NULL;
            if (aw_take('(') && !aw_take(')')) {
                n->a = aw_expr(1);
                if (aw_take(','))
                    n->b = aw_expr(1);
                if (aw_take(','))
                    n->c = aw_expr(1);
                if (!strcmp(n->word, "sprintf")) {
                    n->a->next = n->b;
                    if (n->b) n->b->next = n->c;
                    aw_node *tail = n->c;
                    while (tail && aw_take(',')) {
                        tail->next = aw_expr(1);
                        tail = tail->next;
                    }
                } else if (n->c && (!strcmp(n->word, "split") || !strcmp(n->word, "gensub")) && aw_take(','))
                    n->c->next = aw_expr(1); // GNU split's optional separator array.
                aw_need(')');
            }
        }
    } else if (aw.token == AW_LITERAL || aw.token == AW_NUMBER) {
        if (aw.token == AW_NUMBER)
            n->number = aw.number;
        aw_next();
    } else if (aw_take('$')) {
        n->a = aw_expr(13);
        // A dynamic (or out-of-range) index must be checked when evaluated.
        n->index = SIZE_MAX;
        if (n->a->op == AW_NUMBER && n->a->number < (double)SIZE_MAX)
            n->index = (size_t)n->a->number;
    } else if (aw.token == '+' || aw.token == '-' || aw.token == AW_INC || aw.token == AW_DEC) {
        int op = aw.token;
        aw_next();
        n->op = op == '-' ? AW_NEG : op == '+' ? AW_POS : op == AW_INC ? AW_PREINC : AW_PREDEC;
        n->a = aw_expr(op == AW_INC || op == AW_DEC ? 12 : 10);
    } else if (aw_take('(')) {
        n = aw_expr(1);
        aw_need(')');
    } else
        aw_fail("expected expression");
    if (min <= 12 && (aw.token == AW_INC || aw.token == AW_DEC)) {
        aw_node *post = aw_new(aw.token);
        aw_next();
        post->a = n;
        n = post;
    }
    size_t length = 0;
    for (;;) {
        int membership = aw_keyword("in");
        int prec = membership ? 5 : aw_keyword("else") ? 0 : aw_precedence(aw.token);
        if (prec < min)
            break;
        if (++length > 128)
            aw_fail("expression too long");
        aw_node *parent = aw_new(prec == 7 ? AW_CONCAT : aw.token);
        if (prec != 7)
            aw_next();
        parent->a = n;
        if (membership) {
            if (aw.token != AW_WORD)
                aw_fail("expected array after in");
            parent->op = AW_IN;
            parent->b = aw_new(AW_WORD);
            parent->b->var = aw_lookup(aw.word);
            aw_next();
            aw_subscripts(parent->b);
        } else if (prec == 2) {
            parent->b = aw_expr(1);
            aw_need(':');
            parent->c = aw_expr(1);
        } else
            parent->b = aw_expr(prec + (prec != 1 && prec != 11));
        if (prec == 1 && !n->var && n->op != '$')
            aw_fail("assignment requires variable");
        n = parent;
    }
    aw.depth--;
    return n;
}
static aw_node *aw_block_parse(void);
static void aw_newlines(void) {
    while (aw.token == ';' && aw.cursor[-1] == '\n')
        aw_next();
}
static aw_node *aw_stmt(void);
static aw_node *aw_loop_body(void) {
    aw_newlines();
    if (aw_take(';'))
        return NULL;
    aw.loop_depth++;
    aw_node *body = aw_stmt();
    aw.loop_depth--;
    return body;
}
static aw_node *aw_stmt(void) {
    if (++aw.depth > 80)
        aw_fail("statement too deep");
    aw_node *stmt;
    if (aw_keyword("break") || aw_keyword("continue")) {
        if (!aw.loop_depth)
            aw_fail("loop control outside a loop");
        stmt = aw_new(aw_keyword("break") ? AW_BREAK : AW_CONTINUE);
        aw_next();
    } else if (aw_keyword("do")) {
        stmt = aw_new(AW_DO);
        aw_next();
        stmt->body = aw_loop_body();
        if (stmt->body && stmt->body->op != AW_LIST)
            aw_need(';');
        aw_newlines();
        if (!aw_keyword("while"))
            aw_fail("expected while after do body");
        aw_next();
        aw_need('(');
        stmt->b = aw_expr(1);
        aw_need(')');
    } else if (aw_keyword("for") || aw_keyword("while")) {
        int counted = aw_keyword("for");
        stmt = aw_new(AW_LOOP);
        aw_next();
        aw_need('(');
        if (!counted) {
            stmt->b = aw_expr(1);
        } else {
            if (aw.token != ';')
                stmt->a = aw_expr(1);
            if (stmt->a && stmt->a->op == AW_IN) {
                if (stmt->a->a->op != AW_WORD)
                    aw_fail("expected key");
                stmt->op = AW_FORIN;
                stmt->var = stmt->a->a->var;
                stmt->a = stmt->a->b;
            } else {
                aw_need(';');
                aw_newlines();
                if (aw.token != ';')
                    stmt->b = aw_expr(1);
                aw_need(';');
                aw_newlines();
                if (aw.token != ')')
                    stmt->c = aw_expr(1);
            }
        }
        aw_need(')');
        stmt->body = aw_loop_body();
    } else if (aw_keyword("if")) {
        stmt = aw_new(AW_IF);
        aw_next();
        aw_need('(');
        stmt->a = aw_expr(1);
        aw_need(')');
        while (aw_take(';')) {
        }
        stmt->b = aw_stmt();
        const char *save = aw.cursor;
        int token = aw.token;
        if (token == ';')
            while (aw_take(';')) {
            }
        if (aw_keyword("else")) {
            aw_next();
            while (aw_take(';')) {
            }
            stmt->c = aw_stmt();
        } else if (token == ';') {
            aw.token = token;
            aw.word = "";
            aw.cursor = save;
        }
    } else if (aw_keyword("delete")) {
        aw_next();
        stmt = aw_new(AW_DELETE);
        stmt->a = aw_expr(1);
        if (stmt->a->op != AW_ARRAY && stmt->a->op != AW_WORD)
            aw_fail("expected array after delete");
    } else if (aw_keyword("next") || aw_keyword("nextfile")) {
        int op = aw_keyword("next") ? AW_NEXT : AW_NEXTFILE;
        if (aw.phase != AW_RULE && !(aw.phase == AW_BEGINFILE && op == AW_NEXTFILE))
            aw_fail("invalid next or nextfile in this action");
        aw_next();
        stmt = aw_new(op);
    } else if (aw_keyword("exit")) {
        aw_next();
        stmt = aw_new(AW_EXIT);
        if (aw.token != ';' && aw.token != '}')
            stmt->a = aw_expr(1);
    } else if (aw.token == '{')
        stmt = aw_block_parse();
    else if (aw_keyword("print") || aw_keyword("printf")) {
        stmt = aw_new(aw_keyword("printf") ? AW_PRINTF : AW_PRINT);
        aw_next();
        int parenthesized = stmt->op == AW_PRINTF && aw_take('(');
        aw_node **arg = &stmt->a;
        if (aw.token != ';' && aw.token != '}') {
            do {
                *arg = aw_expr(1);
                arg = &(*arg)->next;
            } while (aw_take(','));
        }
        if (parenthesized)
            aw_need(')');
    } else
        stmt = aw_expr(1);
    aw.depth--;
    return stmt;
}
static aw_node *aw_block_parse(void) {
    aw_need('{');
    aw_node *block = aw_new(AW_LIST), **tail = &block->a;
    while (aw.token != '}') {
        if (aw_take(';'))
            continue;
        aw_node *stmt = aw_stmt();
        *tail = stmt;
        tail = &stmt->next;
        if (stmt->op != AW_FORIN && stmt->op != AW_LOOP && stmt->op != AW_IF &&
            stmt->op != AW_LIST && aw.token != '}' && !aw_take(';'))
            aw_fail("expected statement separator");
    }
    aw_next();
    return block;
}
static void aw_parse(void) {
    aw_next();
    aw_node **tails[AW_PHASES];
    for (size_t i = 0; i < AW_PHASES; i++)
        tails[i] = &aw.rules[i];
    // Source fragments share variables and phase order. A missing closing
    // brace in one fragment cannot consume the start of the next fragment.
    while (aw.token || aw.cursor < aw.program + aw.program_len) {
        if (!aw.token) {
            aw.cursor++;
            aw_next();
            continue;
        }
        if (aw_take(';'))
            continue;
        aw_node *r = aw_new(AW_RULE);
        if (aw_keyword("BEGIN"))
            r->op = AW_BEGIN;
        else if (aw_keyword("END"))
            r->op = AW_END;
        else if (aw_keyword("BEGINFILE")) {
            r->op = AW_BEGINFILE;
            aw.has_beginfile = 1;
        } else if (aw_keyword("ENDFILE"))
            r->op = AW_ENDFILE;
        aw.phase = r->op;
        if (r->op != AW_RULE)
            aw_next();
        if (r->op != AW_BEGIN)
            aw.reads = 1;
        if (r->op == AW_RULE && aw.token != '{') {
            r->a = aw_expr(1);
            if (aw_take(','))
                r->c = aw_expr(1);
        }
        if (r->a && aw.token == ';')
            r->b = aw_new(AW_PRINT);
        else
            r->b = aw_block_parse();
        if (r->b->op == AW_LIST && r->b->a && !r->b->a->next)
            r->b = r->b->a;
        *tails[r->op - AW_RULE] = r;
        tails[r->op - AW_RULE] = &r->next;
    }
}
static aw_node *aw_rules(int phase) { return aw.rules[phase - AW_RULE]; }

// A numeric update reads only its own destination and either a constant
// or a fixed input column. The first interpreted record establishes that
// every destination is a scalar and leaves it holding an AW_NUM.
static int aw_lower_update(aw_node *s, aw_update *u) {
    if (!s->a || s->a->op != AW_WORD)
        return 0;
    aw_var *v = s->a->var;
    if (v == aw.fs || v == aw.rs || v == aw.rt || v == aw.nf || v == aw.nr || v == aw.fnr)
        return 0;
    *u = (aw_update){.dest = &v->value.number, .column = SIZE_MAX};
    if (s->op == AW_INC || s->op == AW_PREINC || s->op == AW_DEC || s->op == AW_PREDEC) {
        u->op = AW_SET;
        u->constant = s->op == AW_INC || s->op == AW_PREINC ? 1 : -1;
        return 1;
    }
    aw_node *rhs = s->b;
    if (s->op >= AW_SET && s->op <= AW_SETPOW)
        u->op = s->op == AW_SET ? AW_SET : "+-*/%^"[s->op - AW_SET];
    else if (s->op == '=' && rhs->op > 0 && rhs->op < 128 && strchr("+-*/%^", rhs->op) &&
             rhs->a->op == AW_WORD && rhs->a->var == v) {
        u->op = rhs->op;
        rhs = rhs->b;
    } else
        return 0;
    if (rhs->op == AW_NUMBER)
        u->constant = rhs->number;
    else if (rhs->op == '$' && rhs->index != SIZE_MAX)
        u->column = rhs->index;
    else
        return 0;
    return 1;
}
// Validate the entire record phase before emitting any instructions. A
// pattern or an unsupported statement keeps all rules on the interpreter.
// Zero updates is valid (e.g. an END-only program).
static size_t aw_compile_updates(aw_update *out) {
    size_t count = 0;
    for (aw_node *r = aw_rules(AW_RULE); r; r = r->next) {
        if (r->a || r->c)
            return SIZE_MAX;
        aw_node *body = r->b;
        for (aw_node *s = body->op == AW_LIST ? body->a : body; s; s = s->next) {
            aw_update u;
            if (!aw_lower_update(s, &u))
                return SIZE_MAX;
            if (out)
                out[count] = u;
            count++;
        }
    }
    return count;
}
// Keep one implementation for the interpreter and both block scans.
// Inlining can reverse commutative operands and change the sign of a NaN
// when both operands are NaNs with different signs.
static __attribute__((noinline)) double aw_arithmetic(int op, double a, double b) {
    if ((op == '/' || op == '%') && b == 0)
        aw_fail("division by zero");
    switch (op) {
    case '+':
        return a + b;
    case '-':
        return a - b;
    case '*':
        return a * b;
    case '/':
        return a / b;
    case '%':
        return fmod(a, b);
    case '^':
        return pow(a, b);
    default:
        aw_fail("invalid arithmetic");
    }
}
static int aw_numeric(aw_value v, double *number) {
    if (v.kind == AW_STRING || v.kind == AW_MISSING)
        return 0;
    if (v.kind != AW_INPUT) {
        *number = v.number;
        return 1;
    }
    char *end;
    *number = aw_number(v.text, &end, aw.nondecimal);
    return end != v.text && !end[strspn(end, " \t\r\n\v\f")];
}
static int aw_truth(aw_value v) {
    double number;
    return aw_numeric(v, &number) ? number != 0 : *aw_text(v) != 0;
}
static const char *aw_record(void) { return aw.count ? aw.fields[0].text : ""; }
static aw_value aw_eval_body(aw_node *n);
static aw_value aw_eval(aw_node *n) {
    if (++aw.depth > 256)
        aw_fail("evaluation too deep");
    aw_value result = aw_eval_body(n);
    aw.depth--;
    return result;
}
// Only ordinary subscripting creates elements. Testing membership, deleting
// a key and advancing through a sparse ARGV must leave absent keys absent.
static aw_var **aw_bucket(const char *key) {
    unsigned h = 2166136261u;
    for (const unsigned char *p = (const unsigned char *)key; *p; p++)
        h = (h ^ *p) * 16777619u;
    return &aw.buckets[h % 1021];
}
// Canonical nonnegative integer keys select gawk's indexed table when
// inserted first. A spelling such as "02" remains a distinct string key.
static unsigned aw_index_key(const char *key) {
    if (!*key || (key[0] == '0' && key[1]))
        return UINT_MAX;
    unsigned index = 0;
    while (*key) {
        unsigned digit = (unsigned char)*key++ - '0';
        if (digit > 9 || index > (INT_MAX - digit) / 10)
            return UINT_MAX;
        index = index * 10 + digit;
    }
    return index;
}
static aw_var *aw_insert(aw_var *array, const char *key, aw_var **bucket) {
    if (array->level >= AW_ARRAY_DEPTH)
        aw_fail("too many array dimensions");
    if (!array->size)
        array->indexed = aw_index_key(key) != UINT_MAX;
    aw_var *item = aw_alloc(&array->entries, sizeof(*item));
    *item = (aw_var){.name = aw_copy(&array->entries, key, strlen(key)),
                     .owner = array,
                     .level = array->level + 1,
                     .sibling = array->items,
                     .bucket = *bucket};
    array->items = item;
    array->size++;
    *bucket = item;
    return item;
}
static aw_var *aw_item(aw_var *array, const char *key, int create) {
    aw_array(array);
    aw_var **bucket = aw_bucket(key);
    for (aw_var *var = *bucket; var; var = var->bucket)
        if (var->owner == array && !strcmp(key, var->name))
            return var;
    return create ? aw_insert(array, key, bucket) : NULL;
}
static void aw_clear_array(aw_var *array);
static void aw_remove(aw_var *item) {
    if (!item)
        return;
    if (item->entries)
        aw_clear_array(item);
    aw_var **bucket = aw_bucket(item->name), **sibling = &item->owner->items;
    while (*bucket != item)
        bucket = &(*bucket)->bucket;
    while (*sibling != item)
        sibling = &(*sibling)->sibling;
    *bucket = item->bucket;
    *sibling = item->sibling;
    item->owner->size--;
    item->owner = NULL;
    free((void *)item->value.text);
}
// Evaluate every subscript before resolving any interior pointer. A later
// expression may replace the parent array (for example via split()).
typedef struct {
    aw_var *root;
    size_t count;
    const char **keys;
} aw_path;
static aw_path aw_path_eval(aw_node *n) {
    if (!n || (n->op != AW_WORD && n->op != AW_ARRAY))
        aw_fail("expected a variable");
    aw_path path = {.root = n->var};
    if (n->op == AW_ARRAY) {
        path.keys = aw_alloc(&aw.temp, n->index * sizeof(*path.keys));
        for (aw_node *key = n->a; key; key = key->next)
            path.keys[path.count++] = aw_text(aw_eval(key));
    }
    return path;
}
static aw_var *aw_resolve_path(aw_path path, int create) {
    aw_var *var = path.root;
    for (size_t i = 0; var && i < path.count; i++)
        var = aw_item(var, path.keys[i], create);
    return var;
}
static aw_var *aw_reference(aw_node *n, int create) {
    if (n->op == AW_WORD) {
        if (n->var == aw.nf && aw.unsplit)
            aw_scan_fields(SIZE_MAX);
        return n->var;
    }
    if (n->op == AW_ARRAY && n->index == 1)
        return aw_item(n->var, aw_text(aw_eval(n->a)), create);
    return aw_resolve_path(aw_path_eval(n), create);
}
static aw_var *aw_slot(aw_node *n) {
    return aw_scalar(aw_reference(n, 1));
}
static int aw_contains_array(aw_var *parent, aw_var *child) {
    for (; child; child = child->owner)
        if (parent == child)
            return 1;
    return 0;
}
static void aw_clear_array(aw_var *array) {
    for (aw_var *item = array->items; item; item = item->sibling) {
        if (item->entries)
            aw_clear_array(item);
        aw_var **link = aw_bucket(item->name);
        while (*link != item)
            link = &(*link)->bucket;
        *link = item->bucket;
        free((void *)item->value.text);
    }
    array->items = NULL;
    array->size = 0;
    aw_clear(&array->entries);
}
static void aw_part(aw_var *array, size_t index, const char *s, size_t len) {
    if (!array) {
        aw_field(aw_input(aw_copy(&aw.saved, s, len)));
        return;
    }
    char key[32];
    snprintf(key, sizeof(key), "%zu", index);
    aw_var *item = aw_insert(array, key, aw_bucket(key));
    char *text = strndup(s, len);
    if (!text)
        aw_fail("out of memory");
    item->role = AW_SCALAR;
    item->value = aw_input(text);
}
// The CSV reader preserves quotes for $0. Only fields starting with a
// quote are decoded, and only a closing quote before a comma or EOF ends
// such a field. The same rules apply to two-argument split().
static size_t aw_csv_split(const char *s, aw_var *parts) {
    if (!*s)
        return 0;
    size_t count = 0;
    char *scratch = NULL;
    for (;;) {
        if (*s == '"') {
            if (!scratch)
                scratch = aw_alloc(&aw.temp, strlen(s));
            char *out = scratch;
            s++;
            while (*s) {
                if (*s == '"') {
                    if (!s[1] || s[1] == ',') {
                        s++;
                        break;
                    }
                    if (s[1] == '"')
                        s++;
                }
                *out++ = *s++;
            }
            aw_part(parts, ++count, scratch, out - scratch);
        } else {
            size_t len = strcspn(s, ",");
            aw_part(parts, ++count, s, len);
            s += len;
        }
        if (!*s)
            return count;
        s++;
    }
}
// The record and split() share separator rules. A regex literal stays a
// regex even when its spelling would be special as a string (e.g. / /).
static size_t aw_split(const char *s, const char *sep, regex_t *rx, aw_var *parts, aw_var *seps) {
    size_t count = 0;
    if (!*s)
        return 0;
    if (!*sep) {
        size_t len = strlen(s);
        for (size_t i = 0; i < len;) {
            size_t n = aw_char_size(s + i, len - i);
            aw_part(parts, ++count, s + i, n);
            i += n;
            if (seps && i < len)
                aw_part(seps, count, "", 0);
        }
    } else if (!rx && !strcmp(sep, " ")) {
        while (*s) {
            size_t space = strspn(s, " \t\n");
            if (seps && space)
                aw_part(seps, count, s, space);
            s += space;
            if (!*s)
                break;
            size_t len = strcspn(s, " \t\n");
            aw_part(parts, ++count, s, len);
            s += len;
        }
    } else {
        if (!rx && sep[1])
            rx = aw_compile(parts ? &aw.dynamic : &aw.sep, sep);
        size_t len = strlen(s), from = 0, scan = 0;
        while (scan < len) {
            size_t begin, end;
            if (rx) {
                // Unlike gsub, split tests word boundaries against each
                // remaining suffix, but ^ still denotes the start of input.
                regmatch_t match;
                int flags = scan ? REG_NOTBOL : 0;
                if (!aw_search(rx, s + scan, len - scan, 0, flags, &match)) {
                    from = scan;
                    break;
                }
                begin = scan + match.rm_so;
                end = scan + match.rm_eo;
                if (begin == end) {
                    // Empty matches don't delimit fields. At an anchor
                    // alone, keep the entire unsplit remainder.
                    if (end == len || !strcmp(sep, "^"))
                        break;
                    scan = end > scan ? end : scan + aw_char_size(s + scan, len - scan);
                    continue;
                }
            } else {
                char delimiters[] = {*sep, '\n', 0};
                const char *next = !parts && !*aw_text(aw.rs->value) ? strpbrk(s + scan, delimiters)
                                                                     : strchr(s + scan, *sep);
                if (!next)
                    break;
                begin = next - s;
                end = begin + 1;
            }
            aw_part(parts, ++count, s + from, begin - from);
            if (seps)
                aw_part(seps, count, s + begin, end - begin);
            from = scan = end;
        }
        aw_part(parts, ++count, s + from, len - from);
    }
    return count;
}
// Keep the separator in effect when $0 was read. A change to FS or RS can
// affect the next record (or a reassignment of $0), never a pending field.
static void aw_set_record(aw_value record) {
    aw.count = 0;
    aw_field(record);
    if (aw.csv) {
        aw_set(aw.nf, aw_num(aw_csv_split(record.text, NULL)));
        return;
    }
    const char *fs = aw_text(aw.fs->value);
    if (*record.text && *fs && !fs[1] && *aw_text(aw.rs->value)) {
        aw.separator = *fs;
        aw.unsplit = record.text;
        return;
    }
    aw.unsplit = NULL;
    size_t nf = aw_split(record.text, fs, NULL, NULL, NULL);
    aw_set(aw.nf, aw_num(nf));
}
// A non-null cursor at the end of a record represents a trailing empty
// field. Only the special whitespace separator discards it.
static void aw_scan_fields(size_t through) {
    const char *p = aw.unsplit;
    if (!p)
        return;
    if (aw.separator == ' ') {
        while (aw.count <= through) {
            p += strspn(p, " \t\n");
            if (!*p) {
                p = NULL;
                break;
            }
            size_t len = strcspn(p, " \t\n");
            aw_field((aw_value){.text = p, .len = len, .kind = AW_SPAN});
            p += len;
        }
    } else {
        while (aw.count <= through) {
            const char *end = strchr(p, aw.separator);
            if (!end) {
                aw_field(aw_input(p));
                p = NULL;
                break;
            }
            aw_field((aw_value){.text = p, .len = end - p, .kind = AW_SPAN});
            p = end + 1;
        }
    }
    aw.unsplit = p;
    if (!p)
        aw_set(aw.nf, aw_num(aw.count - 1));
}
// A missing field reports "unassigned" like an uninitialized variable
// but compares as an empty string, even after assignment to a variable.
static aw_value aw_missing(void) { return (aw_value){.kind = AW_MISSING, .text = ""}; }
// No span escapes the field table. Only a string consumer needs a terminator.
static aw_value aw_field_value(size_t i) {
    if (i >= aw.count) {
        aw_scan_fields(i);
        if (i >= aw.count)
            return aw_missing();
    }
    aw_value *v = &aw.fields[i];
    if (v->kind == AW_SPAN)
        *v = aw_input(v->text[v->len] ? aw_copy(&aw.saved, v->text, v->len) : v->text);
    // The string used for $0 can be rounded by CONVFMT. Arithmetic on
    // the assigned field still sees the original numeric value.
    if (v->kind == AW_NUM)
        return aw_num(v->number);
    return *v;
}
static size_t aw_field_index(aw_node *n) {
    if (n->index != SIZE_MAX)
        return n->index;
    double index = aw_double(aw_eval(n->a));
    if (!isfinite(index) || index < 0)
        aw_fail("invalid field index");
    return index >= (double)SIZE_MAX ? SIZE_MAX : (size_t)index;
}
// In a numeric context the decimal scan can also find the field boundary.
// Leave the cursor at this field for any later string or NF access. For
// longer values, exponents, prefixes, etc., give strtod a terminated field.
static double aw_field_number(size_t i) {
    if (i >= aw.count && aw.unsplit && !aw.nondecimal) {
        if (i > aw.count)
            aw_scan_fields(i - 1);
        const char *p = aw.unsplit;
        if (!p)
            return 0;
        char sep = aw.separator;
        if (sep == ' ')
            p += strspn(p, " \t\n");
        if (*p == sep)
            return 0;
        int negative = *p == '-';
        if (negative || *p == '+') {
            p++;
            if (*p == sep || (unsigned)(*p - '0') > 9)
                return aw_double(aw_field_value(i));
        }
        // 15 decimal digits fit exactly in both int64_t and double. Check
        // the delimiter first, since even a digit can be the separator.
        int64_t number = 0;
        for (size_t digits = 0; ; digits++) {
            if (!*p || *p == sep || (sep == ' ' && (*p == '\t' || *p == '\n')))
                return negative ? -(double)number : (double)number;
            unsigned digit = (unsigned char)*p++ - '0';
            if (digit > 9 || digits == 15)
                break;
            number = number * 10 + digit;
        }
    }
    return aw_double(aw_field_value(i));
}
static aw_value aw_split_array(aw_node *n) {
    aw_node *fourth = n->c ? n->c->next : NULL;
    if (!n->b)
        aw_fail("split requires an array name");
    // Evaluate both strings before clearing either array: they may come
    // from the previous split's fields or separators.
    const char *s = aw_text(aw_eval(n->a));
    aw_path target = aw_path_eval(n->b);
    regex_t *rx = n->c ? n->c->pattern : NULL;
    const char *sep = rx ? n->c->word : aw_text(n->c ? aw_eval(n->c) : aw.fs->value);
    aw_path delimiters = fourth ? aw_path_eval(fourth) : (aw_path){0};
    aw_var *parts = aw_array(aw_resolve_path(target, 1));
    aw_var *seps = fourth ? aw_array(aw_resolve_path(delimiters, 1)) : NULL;
    if (seps && (aw_contains_array(parts, seps) || aw_contains_array(seps, parts)))
        aw_fail("split requires distinct arrays");
    aw_clear_array(parts);
    if (seps)
        aw_clear_array(seps);
    if (aw.csv && !n->c)
        return aw_num(aw_csv_split(s, parts));
    return aw_num(aw_split(s, sep, rx, parts, seps));
}
typedef struct {
    char *data;
    size_t len, cap;
} aw_buffer;
static void aw_put(aw_buffer *buf, const char *s, size_t len) {
    if (len > PTRDIFF_MAX - buf->len - 1)
        aw_fail("string too long");
    size_t need = buf->len + len + 1;
    if (need > buf->cap) {
        size_t cap = buf->cap ? buf->cap * 2 : 64;
        buf->cap = cap > need ? cap : need;
        char *data = aw_alloc(&aw.temp, buf->cap);
        if (buf->len)
            memcpy(data, buf->data, buf->len);
        buf->data = data;
    }
    memcpy(buf->data + buf->len, s, len);
    buf->len += len;
    buf->data[buf->len] = 0;
}
static void aw_replacement(aw_buffer *buf, const char *p, const char *match, size_t len) {
    while (*p) {
        if (*p == '&') {
            aw_put(buf, match, len);
            p++;
        } else if (*p == '\\') {
            // GNU awk turns four runtime backslashes into two. Before '&'
            // pairs also collapse and an odd final backslash quotes the '&'.
            size_t n = strspn(p, "\\");
            size_t keep = 2 * (n / 4) + (p[n] == '&' ? (n % 4) / 2 : n % 4);
            aw_put(buf, p, keep);
            p += n;
            if ((n & 1) && *p == '&')
                aw_put(buf, p++, 1);
        } else {
            size_t n = strcspn(p, "\\&");
            aw_put(buf, p, n);
            p += n;
        }
    }
}
static size_t aw_writable_field(double index) {
    aw_scan_fields(SIZE_MAX);
    // Bound sparse writes before converting an untrusted index to size_t.
    if (!isfinite(index) || index < 0 || index > aw.count + 1048576)
        aw_fail("invalid field index");
    size_t i = (size_t)index;
    if (i >= aw.count) {
        while (aw.count <= i)
            aw_field(aw_missing());
        aw_set(aw.nf, aw_num(i));
    }
    return i;
}
static void aw_rebuild(void) {
    aw_buffer buf = {0};
    const char *ofs = aw_text(aw.ofs->value);
    size_t len = strlen(ofs);
    for (size_t i = 1; i < aw.count; i++) {
        if (i > 1)
            aw_put(&buf, ofs, len);
        const char *s = aw_text(aw_field_value(i));
        aw_put(&buf, s, strlen(s));
    }
    aw.fields[0] = aw_str(buf.data ? aw_copy(&aw.saved, buf.data, buf.len) : "");
}
static void aw_store_field(size_t i, aw_value value) {
    const char *s = aw_text(value);
    value.text = aw_copy(&aw.saved, s, strlen(s));
    if (!i)
        aw_set_record(value);
    else {
        aw.fields[i] = value;
        aw_rebuild();
    }
}
static aw_value aw_store_var(aw_var *var, aw_value value) {
    if (var == aw.nf) {
        size_t nf = aw_writable_field(aw_double(value));
        aw.count = nf + 1;
        aw_rebuild();
        value = aw_num(nf);
    }
    aw_set(var, value);
    return value;
}
static aw_value aw_substitute(aw_node *n, int global) {
    if (!n->b)
        aw_fail("substitution requires a regex and replacement");
    const char *pattern = n->a->pattern ? NULL : aw_text(aw_eval(n->a));
    const char *replacement = aw_text(aw_eval(n->b));
    aw_node *target = n->c;
    aw_var *var = NULL;
    size_t field = 0;
    const char *s;
    if (!target || target->op == '$') {
        if (target)
            field = aw_writable_field(aw_double(aw_eval(target->a)));
        s = field ? aw_text(aw_field_value(field)) : aw_record();
    } else if (target->op == AW_LITERAL || target->op == AW_NUMBER) {
        // As in gawk, substitutions on constants only return a count.
        s = aw_text(aw_eval(target));
    } else {
        var = aw_slot(target);
        s = aw_text(var->value);
    }
    // All arguments are evaluated before taking a pointer to the shared cache.
    regex_t *rx = pattern ? aw_compile(&aw.dynamic, pattern) : n->a->pattern;
    aw_buffer buf = {0};
    regmatch_t m;
    size_t len = strlen(s), scan = 0, from = 0, count = 0;
    int skip_empty = 0;
    while (aw_search(rx, s, len, scan, scan ? REG_NOTBOL : 0, &m)) {
        size_t begin = m.rm_so, end = m.rm_eo;
        // After a nonempty match, gawk suppresses the next empty match
        // at the search position. Empty matches found later still count.
        if (skip_empty && begin == end && begin == scan)
            skip_empty = 0;
        else {
            aw_put(&buf, s + from, begin - from);
            aw_replacement(&buf, replacement, s + begin, end - begin);
            from = end;
            count++;
            if (begin != end)
                skip_empty = 1;
        }
        if (!global || end == len)
            break;
        scan = begin == end ? end + aw_char_size(s + end, len - end) : end;
    }
    if (!count)
        return aw_num(0);
    aw_put(&buf, s + from, len - from);
    aw_value value = aw_str(buf.data);
    if (var) {
        if (var == aw.nf) {
            size_t nf = aw_writable_field(aw_double(value));
            aw.count = nf + 1;
            aw_rebuild();
        }
        aw_set(var, value);
    } else if (!target || target->op == '$')
        aw_store_field(field, value);
    return aw_num(count);
}
static aw_value aw_sprintf(aw_node *arg, size_t *length);

static void aw_capture(aw_var *array, size_t i, const char *key, aw_value value) {
    aw_buffer buf = {0};
    char number[32];
    snprintf(number, sizeof(number), "%zu", i);
    aw_put(&buf, number, strlen(number));
    if (key) {
        const char *sep = aw_text(aw.subsep->value);
        aw_put(&buf, sep, strlen(sep));
        aw_put(&buf, key, strlen(key));
    }
    aw_set(aw_item(array, buf.data, 1), value);
}

static aw_value aw_match(aw_node *n) {
    if (!n->b)
        aw_fail("match expects a string, regex and optional array");
    const char *s = aw_text(aw_eval(n->a));
    regex_t *rx = n->b->pattern;
    const char *pattern = rx ? NULL : aw_text(aw_eval(n->b));
    aw_var *array = n->c ? aw_array(aw_reference(n->c, 1)) : NULL;
    if (!rx)
        rx = aw_compile(&aw.dynamic, pattern);
    if (array)
        aw_clear_array(array);
    size_t count = array ? rx->re_nsub + 1 : 1;
    if (count > 65536) aw_fail("too many capture groups");
    regmatch_t *m = aw_alloc(&aw.temp, count * sizeof(*m));
    int status = regexec(rx, s, count, m, 0);
    if (status && status != REG_NOMATCH) aw_fail("regex search failed");
    aw_value start = aw_num(status ? 0 : aw_char_count(s, m->rm_so) + 1);
    aw_set(aw_lookup("RSTART"), start);
    double length = status ? -1.0 : (double)aw_char_count(s + m->rm_so, m->rm_eo - m->rm_so);
    aw_set(aw_lookup("RLENGTH"), aw_num(length));
    if (array && !status)
        for (size_t i = 0; i < count; i++) {
            if (m[i].rm_so < 0) continue;
            size_t size = m[i].rm_eo - m[i].rm_so;
            aw_capture(array, i, NULL, aw_input(aw_copy(&aw.temp, s + m[i].rm_so, size)));
            aw_capture(array, i, "start", aw_num(aw_char_count(s, m[i].rm_so) + 1));
            aw_capture(array, i, "length", aw_num(aw_char_count(s + m[i].rm_so, size)));
        }
    return start;
}

// GNU gensub returns a string without changing the input record.
static aw_value aw_gensub(aw_node *n) {
    if (!n->c) aw_fail("gensub requires three or four arguments");
    const char *pattern = n->a->pattern ? NULL : aw_text(aw_eval(n->a));
    const char *replace = aw_text(aw_eval(n->b));
    aw_value which = aw_eval(n->c);
    int global = tolower((unsigned char)*aw_text(which)) == 'g';
    double number = fmax(1, trunc(aw_double(which)));
    const char *s = n->c->next ? aw_text(aw_eval(n->c->next)) : aw_record();
    regex_t *rx = pattern ? aw_compile(&aw.dynamic, pattern) : n->a->pattern;
    size_t len = strlen(s), scan = 0, from = 0, count = 0;
    if (len > INT_MAX) aw_fail("regex input too long");
    aw_buffer out = {0};
    int skip_empty = 0;
    while (scan <= len) {
        regmatch_t m[10] = {{(regoff_t)scan, (regoff_t)len}};
        int rc = regexec(rx, s, 10, m, REG_STARTEND | (scan ? REG_NOTBOL : 0));
        if (rc == REG_NOMATCH) break;
        if (rc) aw_fail("regex search failed");
        size_t begin = m->rm_so, end = m->rm_eo;
        if (!(skip_empty && begin == end && begin == scan) && (++count == number || global)) {
            aw_put(&out, s + from, begin - from);
            for (const char *p = replace; *p; p++) {
                int ref = *p == '&' ? 0 : -1;
                if (*p == '\\' && p[1]) {
                    p++;
                    if (isdigit((unsigned char)*p)) ref = *p - '0';
                }
                if (ref < 0) aw_put(&out, p, 1);
                else if (m[ref].rm_so >= 0)
                    aw_put(&out, s + m[ref].rm_so, m[ref].rm_eo - m[ref].rm_so);
            }
            from = end;
            if (!global) break;
        }
        skip_empty = begin != end;
        if (end == len)
            break;
        scan = begin == end ? end + aw_char_size(s + end, len - end) : end;
    }
    aw_put(&out, s + from, len - from);
    return aw_str(out.data);
}
static aw_value aw_change_case(const char *raw, int upper) {
    size_t len = strlen(raw);
    if (!aw.multibyte) {
        char *s = aw_copy(&aw.temp, raw, len);
        for (char *p = s; *p; p++)
            *p = upper ? toupper((unsigned char)*p) : tolower((unsigned char)*p);
        return aw_str(s);
    }
    aw_buffer out = {0};
    for (size_t i = 0; i < len;) {
        wchar_t wc;
        mbstate_t state = {0};
        size_t n = mbrtowc(&wc, raw + i, len - i, &state);
        if (!n || n > len - i) {
            wc = 0xfffd;
            n = 1;
        }
        char bytes[MB_LEN_MAX];
        state = (mbstate_t){0};
        size_t size = wcrtomb(bytes, upper ? towupper(wc) : towlower(wc), &state);
        if (size == (size_t)-1)
            aw_put(&out, raw + i, n);
        else
            aw_put(&out, bytes, size);
        i += n;
    }
    return aw_str(out.data ? out.data : "");
}
// Build a comparison tuple once per entry. Index spelling breaks ties
// deterministically. Numeric value ordering additionally compares the
// original value spelling (e.g. "003" sorts before "3" at equal value).
typedef struct aw_sort_entry {
    const char *key, *text;
    double number;
    unsigned index;
    int string;
    aw_value value;
    aw_var *array;
    struct aw_sort_entry *children;
    size_t count;
} aw_sort_entry;

static int aw_sort_compare(const void *left, const void *right) {
    const aw_sort_entry *a = left, *b = right;
    if (a->string != b->string)
        return a->string - b->string;
    if (isnan(a->number) != isnan(b->number))
        return isnan(a->number) ? 1 : -1;
    if (a->number < b->number)
        return -1;
    if (a->number > b->number)
        return 1;
    int value = strcmp(a->text, b->text);
    if (value)
        return value;
    if (a->index != b->index)
        return a->index < b->index ? -1 : 1;
    return strcmp(a->key, b->key);
}

static aw_sort_entry *aw_snapshot(aw_var *array, const char *order) {
    enum { NATIVE, KEY_STR, KEY_NUM, VAL_STR, VAL_NUM, VAL_TYPE };
    int sort = NATIVE, reverse = 0;
    if (*order && strcmp(order, "@unsorted")) {
        static const char *const modes[] = {
            "", "@ind_str_", "@ind_num_", "@val_str_", "@val_num_", "@val_type_"
        };
        for (int i = KEY_STR; i <= VAL_TYPE; i++) {
            size_t len = strlen(modes[i]);
            if (strncmp(modes[i], order, len))
                continue;
            reverse = !strcmp(order + len, "desc");
            if (reverse || !strcmp(order + len, "asc"))
                sort = i;
            break;
        }
        if (!sort)
            aw_fail("unknown array sorting order");
    }
    if (array->size > PTRDIFF_MAX / sizeof(aw_sort_entry))
        aw_fail("array too large to sort");
    aw_sort_entry *entries = aw_alloc(&aw.temp, array->size * sizeof(*entries));
    size_t count = 0;
    int indexed = array->indexed;
    for (aw_var *var = array->items; var; var = var->sibling) {
        aw_sort_entry *entry = &entries[count++];
        *entry = (aw_sort_entry){.key = aw_copy(&aw.temp, var->name, strlen(var->name)),
                                 .text = "", .value = var->value};
        if (array->indexed && (sort == NATIVE || sort >= VAL_STR)) {
            entry->index = aw_index_key(entry->key);
            if (entry->index == UINT_MAX)
                indexed = 0;
            else if (reverse)
                // Equal values retain ascending integer index order in
                // both directions, unlike ties between string keys.
                entry->index = INT_MAX - entry->index;
        }
        if (sort == KEY_NUM)
            entry->number = aw_number(entry->key, NULL, aw.nondecimal);
        if (var->role == AW_MAP) {
            entry->array = var;
            if (sort >= VAL_STR)
                entry->string = 2; // Arrays follow both numbers and strings.
            continue;
        }
        if (sort == VAL_NUM)
            entry->number = aw_double(var->value);
        if (sort == VAL_TYPE)
            entry->string = !aw_numeric(var->value, &entry->number);
        if (entry->string || sort == VAL_STR || sort == VAL_NUM) {
            if (entry->string)
                entry->number = 0;
            entry->text = aw_text(var->value);
        }
    }
    if (sort || indexed)
        qsort(entries, count, sizeof(*entries), aw_sort_compare);
    if (reverse)
        for (size_t i = 0; i < count / 2; i++) {
            aw_sort_entry swap = entries[i];
            entries[i] = entries[count - i - 1];
            entries[count - i - 1] = swap;
        }
    return entries;
}
// For-in and asorti only consume the top-level keys. asort also needs
// independent copies of entire subtrees, including for an in-place sort.
static void aw_preserve(aw_sort_entry *entries, size_t count, int in_place) {
    for (size_t i = 0; i < count; i++) {
        aw_sort_entry *entry = &entries[i];
        if (entry->array) {
            entry->count = entry->array->size;
            entry->children = aw_snapshot(entry->array, "");
            entry->array = NULL;
            aw_preserve(entry->children, entry->count, in_place);
        } else if (in_place && entry->value.text)
            entry->value.text = aw_copy(&aw.temp, entry->value.text, strlen(entry->value.text));
    }
}
static void aw_restore(aw_var *item, const aw_sort_entry *entry) {
    if (!entry->children) {
        aw_set(item, entry->value);
        return;
    }
    aw_array(item);
    for (size_t i = 0; i < entry->count; i++) {
        const aw_sort_entry *child = &entry->children[i];
        aw_restore(aw_insert(item, child->key, aw_bucket(child->key)), child);
    }
}
static aw_value aw_sort_call(aw_node *n, int indices) {
    aw_path from = aw_path_eval(n->a);
    aw_path to = n->b ? aw_path_eval(n->b) : from;
    const char *order = n->c ? aw_text(aw_eval(n->c)) : "";
    aw_var *source = aw_array(aw_resolve_path(from, 1));
    aw_var *dest = aw_array(aw_resolve_path(to, 1));
    if (source != dest && (aw_contains_array(source, dest) || aw_contains_array(dest, source)))
        aw_fail("sorting requires non-overlapping arrays");
    if (!*order)
        order = indices ? "@ind_str_asc" : "@val_type_asc";
    size_t count = source->size;
    aw_sort_entry *entries = aw_snapshot(source, order);
    if (!indices)
        aw_preserve(entries, count, source == dest);
    aw_clear_array(dest);
    for (size_t i = 0; i < count; i++) {
        char key[32];
        snprintf(key, sizeof(key), "%zu", i + 1);
        aw_var *item = aw_insert(dest, key, aw_bucket(key));
        if (indices)
            aw_set(item, aw_str(entries[i].key));
        else
            aw_restore(item, &entries[i]);
    }
    return aw_num(count);
}
static aw_value aw_inspect(const char *fn, aw_node *arg) {
    aw_var *var = arg->op == AW_WORD || arg->op == AW_ARRAY ? aw_reference(arg, 1) : NULL;
    aw_value value = var ? var->value : aw_eval(arg);
    int array = var && var->role == AW_MAP;
    if (!strcmp(fn, "isarray"))
        return aw_num(array);
    if (!strcmp(fn, "length")) {
        if (array)
            return aw_num(var->size);
        if (arg->op == AW_WORD)
            aw_scalar(var);
        const char *s = aw_text(value);
        return aw_num(aw_char_count(s, strlen(s)));
    }
    if (array)
        return aw_str("array");
    if (var && var->role == AW_UNTYPED)
        return aw_str("untyped");
    if (value.kind == AW_EMPTY || value.kind == AW_MISSING)
        return aw_str("unassigned");
    if (value.kind == AW_NUM)
        return aw_str("number");
    double number;
    return aw_str(aw_numeric(value, &number) ? "strnum" : "string");
}
static aw_value aw_call(aw_node *n) {
    if (!strcmp(n->word, "match")) return aw_match(n);
    if (!strcmp(n->word, "gensub")) return aw_gensub(n);
    if (!strcmp(n->word, "sprintf")) return aw_sprintf(n->a, NULL);

    const char *fn = n->word;
    if (!strcmp(fn, "asort") || !strcmp(fn, "asorti"))
        return aw_sort_call(n, fn[5] == 'i');
    if (!strcmp(fn, "split"))
        return aw_split_array(n);
    if (!strcmp(fn, "sub") || !strcmp(fn, "gsub"))
        return aw_substitute(n, fn[0] == 'g');
    if (!strcmp(fn, "length") && !n->a) {
        const char *s = aw_record();
        return aw_num(aw_char_count(s, strlen(s)));
    }
    if (!n->a)
        aw_fail("function requires an argument");
    if (!n->b && (!strcmp(fn, "length") || !strcmp(fn, "isarray") || !strcmp(fn, "typeof")))
        return aw_inspect(fn, n->a);
    aw_value v = aw_eval(n->a);
    if (!n->b) {
        if (!strcmp(fn, "strtonum")) {
            double value;
            if (aw_numeric(v, &value))
                return aw_num(value);
            const char *s = aw_text(v);
            return aw_num(aw_number(s, NULL, aw.nondecimal || *s == '0'));
        }
        if (!strcmp(fn, "int"))
            return aw_num(trunc(aw_double(v)));
        if (!strcmp(fn, "sqrt"))
            return aw_num(sqrt(aw_double(v)));
        if (!strcmp(fn, "sin"))
            return aw_num(sin(aw_double(v)));
        if (!strcmp(fn, "cos"))
            return aw_num(cos(aw_double(v)));
        if (!strcmp(fn, "exp"))
            return aw_num(exp(aw_double(v)));
        if (!strcmp(fn, "log"))
            return aw_num(log(aw_double(v)));
        if (!strcmp(fn, "tolower") || !strcmp(fn, "toupper"))
            return aw_change_case(aw_text(v), fn[2] == 'u');
    } else {
        const char *s = aw_text(v);
        aw_value arg = aw_eval(n->b);
        if (!strcmp(fn, "index") && !n->c) {
            const char *p = strstr(s, aw_text(arg));
            return aw_num(p ? aw_char_count(s, p - s) + 1 : 0);
        }
        if (!strcmp(fn, "substr")) {
            double start = trunc(aw_double(arg)) - 1;
            size_t len = strlen(s);
            size_t pos = start > 0 && start < len ? (size_t)start : start >= len ? len : 0;
            pos = aw_byte_offset(s, len, pos);
            double count = n->c ? trunc(aw_double(aw_eval(n->c))) : len;
            size_t size = count > 0 && count < len - pos ? (size_t)count
                          : count >= len - pos           ? len - pos
                                                         : 0;
            size = aw_byte_offset(s + pos, len - pos, size);
            return aw_str(aw_copy(&aw.temp, s + pos, size));
        }
    }
    aw_fail("unknown function or incorrect argument count");
}
static double aw_index_expr(aw_node *n) {
    return n->op == AW_NUMBER ? n->number : aw_double(aw_eval(n));
}
// Arithmetic doesn't need a string copy or the original spelling of a
// number. Evaluate computed subscripts just once, in the usual order.
static double aw_eval_number(aw_node *n) {
    if (n->op == '$')
        return aw_field_number(aw_field_index(n));
    if (n->op == AW_NUMBER)
        return n->number;
    return aw_double(aw_eval(n));
}
// Compound assignments always consume and produce numbers. An ordinary
// scalar that is already numeric has no owned string or setter to run.
static double aw_compound(aw_node *n) {
    double b = aw_eval_number(n->b);
    int op = "+-*/%^"[n->op - AW_SET];
    if (n->a->op == '$') {
        size_t i = aw_writable_field(aw_index_expr(n->a->a));
        double result = aw_arithmetic(op, aw_field_number(i), b);
        aw_store_field(i, aw_num(result));
        return result;
    }
    aw_var *v = aw_slot(n->a);
    if (v->value.kind == AW_NUM && v != aw.nf && v != aw.rs) {
        double a = v->value.number;
        v->value.number = op == '+' ? a + b : aw_arithmetic(op, a, b);
        return v->value.number;
    }
    double result = aw_arithmetic(op, aw_double(v->value), b);
    return aw_store_var(v, aw_num(result)).number;
}
static aw_value aw_eval_body(aw_node *n) {
    switch (n->op) {
    case AW_IN: {
        const char *key = aw_text(aw_eval(n->a));
        return aw_num(aw_item(aw_reference(n->b, 1), key, 0) != NULL);
    }
    case AW_REGEX:
        return aw_num(!regexec(n->pattern, aw_record(), 0, NULL, 0));
    case '~':
    case AW_NMATCH: {
        const char *source = aw_text(aw_eval(n->a));
        regex_t *rx = n->b->pattern;
        if (!rx)
            rx = aw_compile(&aw.dynamic, aw_text(aw_eval(n->b)));
        int matched = regexec(rx, source, 0, NULL, 0) == 0;
        return aw_num(n->op == '~' ? matched : !matched);
    }
    case '!':
        return aw_num(!aw_truth(aw_eval(n->a)));
    case '?':
        return aw_eval(aw_truth(aw_eval(n->a)) ? n->b : n->c);
    case AW_AND:
        return aw_num(aw_truth(aw_eval(n->a)) && aw_truth(aw_eval(n->b)));
    case AW_OR:
        return aw_num(aw_truth(aw_eval(n->a)) || aw_truth(aw_eval(n->b)));
    case '>':
    case '<':
    case AW_EQ:
    case AW_NE:
    case AW_GE:
    case AW_LE: {
        aw_value a = aw_eval(n->a);
        aw_value b = aw_eval(n->b);
        int cmp;
        double x, y;
        if (aw_numeric(a, &x) && aw_numeric(b, &y)) {
            if (isnan(x) || isnan(y)) return aw_num(n->op == AW_NE);
            cmp = (x > y) - (x < y);
        } else {
            const char *l = aw_text(a);
            const char *r = aw_text(b);
            cmp = strcmp(l, r);
        }
        return aw_num(n->op == AW_EQ   ? cmp == 0
                      : n->op == AW_NE ? cmp != 0
                      : n->op == '<'   ? cmp < 0
                      : n->op == '>'   ? cmp > 0
                      : n->op == AW_LE ? cmp <= 0
                                       : cmp >= 0);
    }
    case AW_CONCAT: {
        const char *l = aw_text(aw_eval(n->a));
        const char *r = aw_text(aw_eval(n->b));
        size_t k = strlen(l), j = strlen(r);
        if (k > PTRDIFF_MAX - j - 1)
            aw_fail("concatenation too long");
        char *buf = aw_alloc(&aw.temp, k + j + 1);
        memcpy(buf, l, k);
        memcpy(buf + k, r, j + 1);
        return aw_str(buf);
    }
    case AW_NUMBER:
        return aw_num(n->number);
    case AW_LITERAL:
        return aw_str(n->word);
    case AW_CALL:
        return aw_call(n);
    case AW_ARRAY:
    case AW_WORD: {
        aw_value v = aw_slot(n)->value;
        if (v.text)
            v.text = aw_copy(&aw.temp, v.text, strlen(v.text));
        return v;
    }
    case AW_NEG:
    case AW_POS:
        return aw_num(aw_eval_number(n->a) * (n->op == AW_NEG ? -1 : 1));
    case AW_INC:
    case AW_DEC:
    case AW_PREINC:
    case AW_PREDEC: {
        int step = n->op == AW_INC || n->op == AW_PREINC ? 1 : -1;
        int postfix = n->op == AW_INC || n->op == AW_DEC;
        if (n->a->op == '$') {
            // Evaluate the index once, including any side effects in $(i++).
            size_t i = aw_writable_field(aw_index_expr(n->a->a));
            double prev = aw_field_number(i);
            aw_value changed = aw_num(prev + step);
            aw_store_field(i, changed);
            return postfix ? aw_num(prev) : changed;
        }
        aw_var *var = aw_slot(n->a);
        double prev = aw_double(var->value);
        aw_store_var(var, aw_num(prev + step));
        return postfix ? aw_num(prev) : var->value;
    }
    case '=': {
        aw_value right = aw_eval(n->b);
        if (n->a->op != '$')
            return aw_store_var(aw_slot(n->a), right);
        size_t i = aw_writable_field(aw_index_expr(n->a->a));
        aw_store_field(i, right);
        return right;
    }
    case AW_SET:
    case AW_SETSUB:
    case AW_SETMUL:
    case AW_SETDIV:
    case AW_SETMOD:
    case AW_SETPOW:
        return aw_num(aw_compound(n));
    case '+':
    case '-':
    case '*':
    case '/':
    case '%':
    case '^': {
        double a = aw_eval_number(n->a);
        double b = aw_eval_number(n->b);
        return aw_num(aw_arithmetic(n->op, a, b));
    }
    case '$': {
        return aw_field_value(aw_field_index(n));
    }
    default:
        aw_fail("unknown expression");
    }
}
// Parse and validate one conversion at a time. Pointer conversions, length
// modifiers, positional arguments and unbounded widths never reach stdio.
static void aw_convert(aw_buffer *out, const char *spec, ...) {
    va_list args;
    va_start(args, spec);
    int len = vsnprintf(NULL, 0, spec, args);
    va_end(args);
    if (len < 0) aw_fail("invalid format");
    char *buf = aw_alloc(&aw.temp, (size_t)len + 1);
    va_start(args, spec);
    vsnprintf(buf, (size_t)len + 1, spec, args);
    va_end(args);
    aw_put(out, buf, len);
}
// Text precision and alignment are in characters. For a numeric %c,
// GNU awk counts the encoded bytes when calculating padding.
static void aw_text_conversion(aw_buffer *out, aw_value value, char type, int left,
                               size_t width, size_t precision) {
    char encoded[MB_LEN_MAX];
    const char *s;
    size_t bytes, units;
    double num;
    if (type == 's') {
        s = aw_text(value);
        bytes = aw_byte_offset(s, strlen(s), precision);
        units = width ? aw_char_count(s, bytes) : 0;
    } else if (!aw_numeric(value, &num)) {
        s = aw_text(value);
        bytes = *s ? aw_char_size(s, strlen(s)) : 1;
        units = 1;
    } else {
        if (!isfinite(num))
            aw_fail("invalid character");
        unsigned code = (unsigned)fmod(fmod(trunc(num), 4294967296.0) + 4294967296.0, 4294967296.0);
        mbstate_t state = {0};
        bytes = aw.multibyte ? wcrtomb(encoded, (wchar_t)code, &state) : (size_t)-1;
        if (bytes == (size_t)-1) {
            encoded[0] = (char)code;
            bytes = 1;
        }
        s = encoded;
        units = bytes;
    }
    size_t padding = width > units ? width - units : 0;
    if (left)
        aw_put(out, s, bytes);
    if (padding) {
        char *spaces = aw_alloc(&aw.temp, padding);
        memset(spaces, ' ', padding);
        aw_put(out, spaces, padding);
    }
    if (!left)
        aw_put(out, s, bytes);
}
static aw_value aw_sprintf(aw_node *arg, size_t *length) {
    aw_buffer out = {0};
    if (!arg)
        aw_fail("missing format");
    const char *format = aw_text(aw_eval(arg));
    for (const char *p = format; *p;) {
        if (*p != '%') {
            aw_put(&out, p++, 1);
            continue;
        }
        const char *start = p++;
        if (*p == '%') {
            aw_put(&out, "%", 1);
            p++;
            continue;
        }
        p += strspn(p, "-+ #0");
        size_t width = 0, precision = SIZE_MAX;
        for (int part = 0; part < 2; part++) {
            unsigned digits = 0;
            while (isdigit((unsigned char)*p)) {
                digits = digits * 10 + (*p++ - '0');
                if (digits > 65536)
                    aw_fail("field width too large");
            }
            if (part)
                precision = digits;
            else
                width = digits;
            if (part || *p != '.')
                break;
            p++;
        }
        if (!*p || !strchr("sdifegEGFcouxX", *p) || p - start > 30)
            aw_fail("unsupported printf conversion");
        char spec[36];
        char type = *p++;
        memcpy(spec, start, p - start);
        spec[p - start] = 0;
        arg = arg->next;
        if (!arg)
            aw_fail("too few printf arguments");
        aw_value value = aw_eval(arg);
        if (type == 's' || type == 'c')
            aw_text_conversion(&out, value, type, strchr(spec, '-') != NULL, width, precision);
        else {
            double num = aw_double(value);
            if (!isfinite(num)) {
                const char *special = aw_nonfinite(num, isupper((unsigned char)type));
                aw_text_conversion(&out, aw_str(special), 's', strchr(spec, '-') != NULL,
                                   width, SIZE_MAX);
                continue;
            }
            if (strchr("fegEGF", type)) {
                aw_convert(&out, spec, num);
                continue;
            }
            // Insert our own fixed length modifier *after* validating the
            // conversion. Check both ends before casting a double to 64 bits.
            char *suffix = spec + (p - start) - 1;
            num = trunc(num);
            if (strchr("di", type)) {
                if (num >= -0x1p63 && num < 0x1p63) {
                    strcpy(suffix, "lld");
                    aw_convert(&out, spec, (long long)num);
                } else {
                    char *point = strchr(spec, '.');
                    strcpy(point ? point : suffix, ".0f");
                    aw_convert(&out, spec, num);
                }
            } else if (num < -0x1p63 || num > 0x1p64) {
                *suffix = 'g';
                aw_convert(&out, spec, num);
            } else {
                unsigned long long integer = num < 0 ? (unsigned long long)(long long)num
                                            : num == 0x1p64 ? ULLONG_MAX
                                                            : (unsigned long long)num;
                strcpy(suffix, "ll");
                suffix[2] = type;
                suffix[3] = 0;
                aw_convert(&out, spec, integer);
            }
        }
    }
    if (length)
        *length = out.len;
    return aw_str(out.data ? out.data : "");
}
// Consume jumps at the nearest enclosing loop. A continue still advances
// the for-loop counter. Record-level next and exit pass through every loop.
static int aw_advance(void) {
    int advance = !aw.skipping && aw.jump != AW_BREAK;
    aw.jump = 0;
    return advance;
}
static void aw_exec(aw_node *n) {
    if (!n || aw.skipping || aw.jump)
        return;
    if (n->op >= AW_SET && n->op <= AW_SETPOW) {
        aw_compound(n);
        return;
    }
    if (n->op == AW_DELETE) {
        if (n->a->op == AW_ARRAY)
            aw_remove(aw_reference(n->a, 0));
        else
            aw_clear_array(aw_array(n->a->var));
        return;
    }
    if (n->op == AW_BREAK || n->op == AW_CONTINUE) {
        aw.jump = n->op;
        return;
    }
    if (n->op == AW_PRINTF) {
        size_t len;
        aw_value formatted = aw_sprintf(n->a, &len);
        if (fwrite(formatted.text, 1, len, stdout) != len)
            aw_fail("output error");
        return;
    }
    if (n->op == AW_FORIN || n->op == AW_LOOP || n->op == AW_DO) {
        aw_block *mark = aw.temp;
        size_t left = mark ? mark->left : 0;
        if (n->op == AW_FORIN) {
            // A split in the body may release the very array being traversed.
            aw_var *array = aw_array(aw_reference(n->a, 1));
            aw_var *order = aw_item(aw.procinfo, "sorted_in", 0);
            size_t count = array->size;
            aw_sort_entry *keys = aw_snapshot(array, count && order ? aw_text(order->value) : "");
            aw_block *keys_mark = aw.temp;
            size_t keys_left = keys_mark ? keys_mark->left : 0;
            for (size_t i = 0; i < count && !aw.skipping; i++) {
                aw_set(n->var, aw_input(keys[i].key));
                aw_exec(n->body);
                if (!aw_advance())
                    break;
                aw_rewind(keys_mark, keys_left);
            }
        } else {
            if (n->a)
                aw_eval(n->a);
            int first = n->op == AW_DO;
            while (first || !n->b || aw_truth(aw_eval(n->b))) {
                first = 0;
                aw_exec(n->body);
                if (!aw_advance())
                    break;
                if (n->c)
                    aw_eval(n->c);
                aw_rewind(mark, left);
            }
        }
        aw_rewind(mark, left);
        return;
    }
    if (n->op == AW_IF) {
        aw_exec(aw_truth(aw_eval(n->a)) ? n->b : n->c);
        return;
    }
    if (n->op == AW_NEXT || n->op == AW_NEXTFILE) {
        aw.skipping = n->op;
        return;
    }
    if (n->op == AW_EXIT) {
        if (n->a) {
            double code = aw_double(aw_eval(n->a));
            if (!isfinite(code))
                aw_fail("invalid exit code");
            aw.exit_status = (unsigned char)(int)fmod(code, 256);
        }
        aw.done = aw.skipping = 1;
        return;
    }
    if (n->op == AW_LIST) {
        for (aw_node *s = n->a; s && !aw.skipping && !aw.jump; s = s->next)
            aw_exec(s);
        return;
    }
    if (n->op != AW_PRINT) {
        aw_eval(n);
        return;
    }
    if (!n->a && aw.count)
        fputs(aw_record(), stdout);
    for (aw_node *s = n->a; s; s = s->next) {
        if (s != n->a)
            fputs(aw_text(aw.ofs->value), stdout);
        fputs(aw_format_number(aw_eval(s), aw.ofmt), stdout);
    }
    fputs(aw_text(aw.ors->value), stdout);
    if (ferror(stdout))
        aw_fail("output error");
}

static void aw_run(int phase) {
    aw.skipping = 0;
    for (aw_node *r = aw_rules(phase); r && !aw.skipping; r = r->next) {
        if (r->a && !r->active && !aw_truth(aw_eval(r->a)))
            continue;
        if (r->c)
            r->active = !aw_truth(aw_eval(r->c));
        aw_exec(r->b);
    }
}
static void aw_append(const char *s, size_t len) {
    if (aw.program_len > PTRDIFF_MAX - 2 ||
        len > PTRDIFF_MAX - aw.program_len - 2 || memchr(s, 0, len))
        aw_fail("invalid program");
    aw.program = aw_resize(aw.program, aw.program_len + len + 2);
    memcpy(aw.program + aw.program_len, s, len);
    aw.program_len += len;
    aw.program[aw.program_len++] = 10;
    aw.program[aw.program_len] = 0;
}
static o_num o_awk_option(o_bytes name, o_bytes value) {
    if (aw.ready || aw.error)
        return 2;
    if (setjmp(aw.abort))
        return 2;
    aw_defaults();
    char *opt = aw_arg(name), *s = aw_arg(value);
    if (!strcmp(opt, "k"))
        aw.csv = 1;
    else if (!strcmp(opt, "b"))
        aw.bytes_only = 1;
    else if (!strcmp(opt, "n"))
        aw.nondecimal = 1;
    else if (!strcmp(opt, "F"))
        aw_set(aw.fs, aw_str(aw_unescape(s, 0)));
    else if (!strcmp(opt, "v")) {
        if (!aw_assignment(s))
            aw_fail("expected name=value");
    } else if (!strcmp(opt, "e")) {
        aw_append(s, strlen(s));
        aw.program_len++; // Preserve the terminating NUL between fragments.
    } else if (!strcmp(opt, "f") || !strcmp(opt, "E")) {
        if (*opt == 'E')
            aw.literal_args = 1;
        aw.file = !strcmp(s, "-") ? stdin : fopen(s, "r");
        if (!aw.file)
            aw_fail("could not open program");
        ssize_t n;
        while ((n = getline(&aw.line, &aw.line_cap, aw.file)) >= 0) {
            if (n && aw.line[n - 1] == 10)
                n--;
            aw_append(aw.line, n);
        }
        if (ferror(aw.file))
            aw_fail("program read failed");
        if (aw.program_len && aw.program[aw.program_len - 1])
            aw.program_len++;
        if (aw.file != stdin)
            fclose(aw.file);
        aw.file = NULL;
    } else
        aw_fail("unknown option");
    return 0;
}
static aw_var *aw_operand(size_t index, int create) {
    char key[32];
    snprintf(key, sizeof key, "%zu", index);
    return aw_item(aw.argv, key, create);
}
static o_num o_awk_operand(o_bytes value) {
    if (aw.ready || aw.error)
        return 2;
    if (setjmp(aw.abort))
        return 2;
    aw_defaults();
    aw_set(aw_operand(aw.argv->size + 1, 1), aw_input(aw_arg(value)));
    return 0;
}
static o_num o_awk_init(o_bytes program) {
    if (aw.ready || aw.error)
        return 2;
    if (setjmp(aw.abort))
        return aw.error;
    aw_defaults();
    // Keep decimal syntax fixed and leave the caller's locale intact.
    aw.ctype = newlocale(LC_CTYPE_MASK, aw.bytes_only ? "C" : "", (locale_t)0);
    if (aw.ctype) {
        aw.previous_locale = uselocale(aw.ctype);
        aw.multibyte = MB_CUR_MAX > 1;
    }
    aw.procinfo = aw_lookup("PROCINFO");
    aw_set(aw_item(aw.procinfo, "FS", 1), aw_str("FS"));
    if (aw.csv)
        aw_set(aw_item(aw.procinfo, "CSV", 1), aw_num(1));
    else
        aw_record_separator(aw_text(aw.rs->value));
    aw_set(aw_operand(0, 1), aw_str("oawk"));
    aw_set(aw.argc, aw_num(aw.argv->size));
    aw_append(aw_arg(program), program.n);
    aw.cursor = aw.program;
    aw.parsing = 1;
    aw_parse();
    aw.update_count = aw_compile_updates(NULL);
    if (aw.update_count && aw.update_count != SIZE_MAX) {
        aw.updates = aw_alloc(&aw.code, aw.update_count * sizeof(*aw.updates));
        aw_compile_updates(aw.updates);
    }
    aw.parsing = 0;
    aw.ready = 1;
    aw_run(AW_BEGIN);
    return 0;
}
typedef struct {
    char *next, *end;     // Entire remaining input after a regex separator.
    char *cursor, *limit; // Unconsumed bytes of the regular-file block.
    int started, regular, binary;
} aw_reader;

// REG_STARTEND bounds the search without rescanning the entire suffix for
// its length on every record. Only the start of the file can match ^.
static char *aw_regex_record(aw_reader *reader, char *start) {
    size_t len = reader->end - start;
    if (len > INT_MAX)
        aw_fail("input too large for regex record separator");
    regmatch_t match = {.rm_so = 0, .rm_eo = (regoff_t)len};
    int flags = REG_STARTEND | (reader->started ? REG_NOTBOL : 0);
    for (;;) {
        int result = regexec(&aw.record_sep, start, 1, &match, flags);
        if (result == REG_NOMATCH)
            break;
        if (result)
            aw_fail("record separator match failed");
        if (match.rm_so != match.rm_eo) {
            reader->next = start + match.rm_eo;
            return start + match.rm_so;
        }
        // A zero-width match never consumes a record separator.
        if ((size_t)match.rm_eo == len)
            break;
        match.rm_so = match.rm_eo + (regoff_t)aw_char_size(start + match.rm_eo, len - match.rm_eo);
        match.rm_eo = (regoff_t)len;
        flags |= REG_NOTBOL;
    }
    reader->next = reader->end;
    return reader->end;
}

// Complete a literal record spanning a block boundary, or switch to regex
// mode without dropping the bytes already read.
static size_t aw_read_suffix(aw_reader *reader, int delimiter) {
    if (reader->binary)
        aw_fail("binary record unsupported");
    size_t prefix = reader->cursor ? (size_t)(reader->limit - reader->cursor) : 0;
    ssize_t got = getdelim(&aw.line, &aw.line_cap, delimiter, aw.file);
    if (got < 0 && !feof(aw.file))
        aw_fail("read failed");
    size_t n = got > 0 ? (size_t)got : 0;
    if (n && memchr(aw.line, 0, n))
        aw_fail("binary record unsupported");
    if (prefix) {
        if (n > PTRDIFF_MAX - prefix - 1)
            aw_fail("record too large");
        if (prefix + n + 1 > aw.line_cap) {
            aw.line_cap = prefix + n + 1;
            aw.line = aw_resize(aw.line, aw.line_cap);
        }
        memmove(aw.line + prefix, aw.line, n);
        memcpy(aw.line, reader->cursor, prefix);
        aw.line[prefix + n] = 0;
        reader->cursor = reader->limit;
    }
    return prefix + n;
}
static int aw_fill_block(aw_reader *reader) {
    if (reader->binary)
        aw_fail("binary record unsupported");
    enum { BLOCK = 65536 };
    if (!aw.chunk)
        aw.chunk = aw_resize(NULL, BLOCK);
    size_t n = fread(aw.chunk, 1, BLOCK, aw.file);
    if (!n)
        return 0;
    reader->cursor = aw.chunk;
    // A NUL in a later record must not preempt exit or nextfile.
    char *nul = memchr(aw.chunk, 0, n);
    reader->binary = nul != NULL;
    reader->limit = nul ? nul : aw.chunk + n;
    return 1;
}
static void aw_terminator(const char *rs) {
    aw_value rt = aw.rt->value;
    if (rt.kind != AW_STRING || *rt.text != *rs || rt.text[1])
        aw_set(aw.rt, aw_str(rs));
}
static void aw_line_put(size_t n, int c) {
    if (n >= aw.line_cap) {
        if (n > PTRDIFF_MAX / 2)
            aw_fail("record too large");
        aw.line_cap = n ? n * 2 : AW_BLOCK_SIZE;
        aw.line = aw_resize(aw.line, aw.line_cap);
    }
    aw.line[n] = (char)c;
}
// An odd number of quotes keeps the record open across physical lines.
// Doubled quotes toggle twice. Read up to the terminator without waiting
// for the next record on a live pipe.
static char *aw_csv_record(void) {
    size_t len = 0;
    int quoted = 0;
    for (;;) {
        int c = getc_unlocked(aw.file);
        if (c == '\n' || c == EOF) {
            if (c == EOF && !len)
                return NULL;
            if (len && aw.line[len - 1] == '\r')
                len--;
            if (c == EOF || !quoted) {
                if (c == EOF) {
                    aw_set(aw.rt, (aw_value){0});
                    if (!len)
                        return NULL;
                } else
                    aw_terminator("\n");
                aw_line_put(len, 0);
                return aw.line;
            }
        }
        if (!c)
            aw_fail("binary record unsupported");
        if (c == '"')
            quoted = !quoted;
        aw_line_put(len++, c);
    }
}
// RS="" skips leading newlines and treats runs of two or more as one
// terminator. The first non-newline after it belongs to the next record,
// which can use a different RS, so leave that byte in the original stream.
static char *aw_paragraph(aw_reader *reader) {
    size_t len = 0, newlines = 0;
    int skipped = 0;
    for (;;) {
        int buffered = reader->cursor != reader->limit;
        int c = buffered ? (unsigned char)*reader->cursor
                         : reader->binary ? 0 : getc_unlocked(aw.file);
        if (c == EOF || (c != '\n' && newlines >= 2)) {
            if (!buffered && !reader->binary && c != EOF && ungetc(c, aw.file) == EOF)
                aw_fail("read failed");
            break;
        }
        if (!c)
            aw_fail("binary record unsupported");
        if (buffered)
            reader->cursor++;
        if (!len && c == '\n') {
            skipped = 1;
            continue;
        }
        aw_line_put(len++, c);
        newlines = c == '\n' ? newlines + 1 : 0;
    }
    if (!len) {
        if (skipped)
            aw_set(aw.rt, (aw_value){0});
        return NULL;
    }
    // At EOF even a single trailing newline counts as the terminator.
    aw_line_put(len, 0);
    size_t end = len - newlines;
    aw_set(aw.rt, newlines ? aw_str(aw.line + end) : (aw_value){0});
    aw.line[end] = 0;
    reader->started = 1;
    return aw.line;
}
static char *aw_read_record(aw_reader *reader) {
    if (aw.csv)
        return aw_csv_record();
    const char *rs = aw_text(aw.rs->value);
    int literal = *rs && !rs[1];
    if (!reader->next) {
        if (!*rs)
            return aw_paragraph(reader);
        if (literal && reader->regular) {
            if (reader->cursor == reader->limit && !aw_fill_block(reader))
                return NULL;
            char *start = reader->cursor;
            char *term = memchr(start, *rs, reader->limit - start);
            if (term) {
                *term = 0;
                reader->cursor = term + 1;
                reader->started = 1;
                aw_terminator(rs);
                return start;
            }
        }
        size_t n = aw_read_suffix(reader, literal ? (unsigned char)*rs : 0);
        if (!n)
            return NULL;
        if (literal) {
            if (aw.line[n - 1] == *rs) {
                aw.line[n - 1] = 0;
                aw_terminator(rs);
            } else
                aw_set(aw.rt, (aw_value){0});
            reader->started = 1;
            return aw.line;
        }
        reader->next = aw.line;
        reader->end = aw.line + n;
    }
    char *start = reader->next;
    if (!*rs)
        start += strspn(start, "\n");
    if (start == reader->end) {
        if (start != reader->next)
            aw_set(aw.rt, (aw_value){0});
        return NULL;
    }
    char *term;
    if (!*rs) {
        term = strstr(start, "\n\n");
        if (!term) {
            // Even a single trailing newline belongs to RT at EOF.
            term = reader->end;
            if (term[-1] == '\n')
                term--;
        }
        reader->next = term + strspn(term, "\n");
    } else if (literal) {
        term = strchr(start, *rs);
        if (!term)
            term = reader->end;
        reader->next = term + (term != reader->end);
    } else
        term = aw_regex_record(reader, start);
    reader->started = 1;
    // Copy RT before terminating $0, preserving the next record's first byte.
    char saved = *reader->next;
    *reader->next = 0;
    aw_set(aw.rt, term == reader->next ? (aw_value){0} : aw_str(term));
    *reader->next = saved;
    *term = 0;
    return start;
}
static void aw_increment(aw_var *counter) {
    if (counter->value.kind == AW_NUM)
        counter->value.number++;
    else
        aw_set(counter, aw_num(aw_double(counter->value) + 1));
}
// The block is writable and contains the ending delimiter. For non-integer
// spellings, bound strtod to exactly this field and restore the original byte
// for other operations, ENDFILE and END.
static double aw_bounded_double(char *p, char *end) {
    char saved = *end;
    *end = 0;
    double value = aw_number(p, NULL, aw.nondecimal);
    *end = saved;
    return value;
}
static double aw_span_number(char *p, char *end) {
    if (end - p > 15)
        return aw_bounded_double(p, end);
    int64_t n = 0;
    for (char *q = p; q < end; q++) {
        unsigned digit = (unsigned char)*q - '0';
        if (digit > 9)
            return aw_bounded_double(p, end);
        n = n * 10 + digit;
    }
    return (double)n;
}
static double aw_column_number(char *p, char *end, char fs, size_t column) {
    if (!column)
        return aw_span_number(p, end);
    while (--column) {
        char *sep = memchr(p, fs, end - p);
        if (!sep)
            return 0;
        p = sep + 1;
    }
    char *sep = memchr(p, fs, end - p);
    return aw_span_number(p, sep ? sep : end);
}
#ifdef __SSE2__
// Each bit marks the corresponding byte. Only complete rows are consumed;
// the next window starts immediately after the last record delimiter.
static uint64_t aw_delimiters(const char *p, char byte) {
    __m128i delimiter = _mm_set1_epi8(byte);
    uint64_t mask = 0;
    for (int i = 0; i < 64; i += 16) {
        __m128i bytes = _mm_loadu_si128((const __m128i *)(p + i));
        mask |= (uint64_t)_mm_movemask_epi8(_mm_cmpeq_epi8(bytes, delimiter)) << i;
    }
    return mask;
}
#endif
static double aw_mask_number(char *base, char *start, char *end, uint64_t fields, size_t column) {
    if (!column)
        return aw_span_number(start, end);
    while (--column) {
        if (!fields)
            return 0;
        start = base + __builtin_ctzll(fields) + 1;
        fields &= fields - 1;
    }
    return aw_span_number(start, fields ? base + __builtin_ctzll(fields) : end);
}
// Inline to select the column lookup once per scan, outside the instruction loop.
static inline __attribute__((always_inline)) void
aw_update_row(char *start, char *end, char fs, char *base, uint64_t fields) {
    size_t count = aw.update_count;
    const aw_update *ops = aw.updates;
    for (size_t i = 0; i < count; i++) {
        const aw_update *u = &ops[i];
        double b = u->constant;
        if (u->column != SIZE_MAX)
            b = base ? aw_mask_number(base, start, end, fields, u->column)
                     : aw_column_number(start, end, fs, u->column);
        double a = *u->dest;
        // As in aw_compound, only += has the direct addition path. Keep
        // ordinary binary expressions on aw_arithmetic (including NaNs).
        *u->dest = u->op == AW_SET ? a + b : aw_arithmetic(u->op, a, b);
    }
}
// After the first interpreted record of a block, RT and the separators
// stay fixed. Preserve source order and increment even fractional or very
// large counters once per record. Only the last $0 is observable afterwards.
static void aw_update_block(aw_reader *reader) {
    const char *fs = aw.fs->value.text, *rs = aw.rs->value.text;
    if (aw.nondecimal || !fs || !*fs || *fs == ' ' || fs[1] || !rs || !*rs || rs[1])
        return;
    double nr = aw.nr->value.number, fnr = aw.fnr->value.number;
    char *p = reader->cursor, *last = NULL;
    while (p < reader->limit) {
#ifdef __SSE2__
        if (reader->limit - p >= 64) {
            char *base = p;
            uint64_t rows = aw_delimiters(base, *rs);
            if (rows) {
                uint64_t fields = aw_delimiters(base, *fs);
                do {
                    uint64_t before = (rows & -rows) - 1;
                    char *end = base + __builtin_ctzll(rows);
                    nr++;
                    fnr++;
                    aw_update_row(p, end, *fs, base, fields & before);
                    // Drop this row and its terminator, even when FS == RS.
                    fields &= ~(before | (before + 1));
                    rows &= rows - 1;
                    last = p;
                    p = end + 1;
                } while (rows);
                continue;
            }
        }
#endif
        // Wide records, short tails and targets without SIMD.
        char *end = memchr(p, *rs, reader->limit - p);
        if (!end)
            break;
        nr++;
        fnr++;
        aw_update_row(p, end, *fs, NULL, 0);
        last = p;
        p = end + 1;
    }
    if (last) {
        reader->cursor = p;
        aw.nr->value.number = nr;
        aw.fnr->value.number = fnr;
        p[-1] = 0;
        aw_set_record(aw_input(last));
    }
}
static void aw_read_records(int regular) {
    aw_reader reader = {.regular = regular};
    char *record;
    while ((record = aw_read_record(&reader))) {
        aw_increment(aw.nr);
        aw_increment(aw.fnr);
        aw_reset(&aw.temp);
        aw_reset(&aw.saved);
        // The block remains live through ENDFILE and END. getdelim's buffer
        // can change even on an unsuccessful read, so preserve those records.
        if (reader.next || record == aw.line)
            record = aw_copy(&aw.saved, record, strlen(record));
        aw_set_record(aw_input(record));
        aw_run(AW_RULE);
        if (aw.done || aw.skipping == AW_NEXTFILE)
            break;
        if (reader.cursor != reader.limit && aw.update_count != SIZE_MAX)
            aw_update_block(&reader);
    }
    if (ferror(aw.file))
        aw_fail("read failed");
}
static void aw_read_file(const char *s) {
    aw.file = !strcmp(s, "-") ? stdin : fopen(s, "r");
    int error = aw.file ? 0 : errno;
    // Repeating "-" opens an empty input, even when nextfile discarded stdin
    // before its first record. Never drain an unbounded pipe just to skip it.
    int repeated_stdin = aw.file == stdin && aw.stdin_used;
    if (aw.file == stdin)
        aw.stdin_used = 1;
    struct stat info;
    int have_stat = aw.file && !fstat(fileno(aw.file), &info);
    if (have_stat && S_ISDIR(info.st_mode))
        error = EISDIR;
    aw_set(aw.filename, aw_str(s));
    aw_set(aw.fnr, aw_num(0));
    aw_set(aw_lookup("ERRNO"), aw_str(error ? strerror(error) : ""));
    // Without BEGINFILE, an empty input preserves the last record for END.
    if (aw.has_beginfile) {
        aw_clear(&aw.temp);
        aw_clear(&aw.saved);
        aw.unsplit = NULL;
        aw.count = 0;
        aw_set(aw.nf, aw_num(0));
    }
    aw_run(AW_BEGINFILE);
    if (!aw.done && aw.skipping != AW_NEXTFILE) {
        if (error == EISDIR)
            fprintf(stderr, "oawk: skipping directory '%s'\n", s);
        else if (error)
            aw_fail("could not open input");
        else if (!repeated_stdin)
            aw_read_records(have_stat && S_ISREG(info.st_mode));
    }
    // A skipped but successfully opened file still gets its closing action.
    if (!error && !aw.done)
        aw_run(AW_ENDFILE);
    if (aw.file && aw.file != stdin)
        fclose(aw.file);
    aw.file = NULL;
}
static o_num o_awk_inputs(void) {
    if (!aw.ready || aw.error)
        return 2;
    if (setjmp(aw.abort))
        return 2;
    if (aw.done || !aw.reads)
        return 0;
    int has_file = 0;
    for (size_t i = 1; !aw.done && i < aw_double(aw.argc->value); i++) {
        aw_var *entry = aw_operand(i, 0);
        if (!entry)
            continue;
        const char *arg = aw_text(entry->value);
        if (!*arg)
            continue;
        aw_set(aw.argind, aw_num(i));
        // Assignment parsing splits name=value in place. Preserve ARGV and
        // keep names alive even if a later action deletes the argument.
        char *s = aw_copy(&aw.code, arg, strlen(arg));
        if (aw.literal_args || !aw_assignment(s)) {
            has_file = 1;
            aw_read_file(s);
        }
    }
    if (!has_file && !aw.done)
        aw_read_file("-");
    return 0;
}
static o_num o_awk_finish(void) {
    if (aw.ready && !aw.error) {
        if (!setjmp(aw.abort))
            aw_run(AW_END);
    }
    int status = aw.error ? aw.error : aw.exit_status;
    for (aw_node *r = aw.regexes; r; r = r->release)
        regfree(r->pattern);
    if (aw.file && aw.file != stdin)
        fclose(aw.file);
    if (aw.has_record_sep)
        regfree(&aw.record_sep);
    aw_release_regex(&aw.sep);
    aw_release_regex(&aw.dynamic);
    for (aw_var *v = aw.vars; v; v = v->next) {
        free((void *)v->value.text);
        aw_clear_array(v);
    }
    free(aw.line);
    free(aw.chunk);
    free(aw.fields);
    free(aw.program);
    aw_clear(&aw.temp);
    aw_clear(&aw.saved);
    aw_clear(&aw.code);
    if (aw.previous_locale)
        uselocale(aw.previous_locale);
    if (aw.ctype)
        freelocale(aw.ctype);
    memset(&aw, 0, sizeof aw);
    return status;
}
