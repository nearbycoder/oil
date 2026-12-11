// Host-side pattern matching. The Oil caller owns CLI parsing and file selection.
// Each option is copied, so a borrowed Oil slice never outlives its owner.
#pragma once
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>

typedef struct {
    unsigned char *text;
    size_t size;
    pcre2_code *code;
    pcre2_match_data *match;
} og_pattern;

typedef enum { OG_LINES, OG_COUNT, OG_OCCURRENCES, OG_FILES, OG_WITHOUT } og_mode;

static struct {
    og_pattern *patterns;
    size_t length;
    int casing; // 0 sensitive, 1 insensitive, 2 smart
    o_bool fixed, word, full, invert, bytes, no_messages;
    og_mode mode;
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

static o_num o_search_option(o_bytes name, o_bytes value) {
    if (og.initialized)
        return og_error("options must precede search");
#define OG_OPT(s) o_equal(name, O_BYTES(s))
    if (OG_OPT("regexp"))
        return og_add(value);
    if (OG_OPT("file"))
        return og_patterns_from(value);
    if (OG_OPT("fixed-strings"))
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
    else if (OG_OPT("line-number"))
        og.number = 1;
    else if (OG_OPT("no-line-number"))
        og.number = 0;
    else if (OG_OPT("byte-offset"))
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
    else if (OG_OPT("max-count")) {
        o_result x = o_parse_u64(value);
        if (!x.ok)
            return og_error("invalid --max-count");
        og.max = x.value;
        og.limited = 1;
    } else if (OG_OPT("color") &&
               (o_equal(value, O_BYTES("never")) || o_equal(value, O_BYTES("auto"))))
        return 0;
    else if (OG_OPT("pcre2"))
        return 0;
    else
        return og_error("unsupported search option");
#undef OG_OPT
    return 0;
}

static o_num o_search_init(void) {
    if (og.failed || og.initialized || !og.pattern_given)
        return og_error("missing pattern or invalid search state");
    og.initialized = 1;
    if (!og.limited)
        og.max = ~0ULL;
    o_bool insensitive = og.casing != 0;
    if (og.casing == 2) {
        for (size_t i = 0; i < og.length; i++) {
            const og_pattern *p = &og.patterns[i];
            for (size_t j = 0; j < p->size; j++)
                if (p->text[j] >= 'A' && p->text[j] <= 'Z')
                    insensitive = 0;
        }
    }
    uint32_t flags = og.bytes ? 0 : PCRE2_UTF | PCRE2_UCP | PCRE2_MATCH_INVALID_UTF;
    if (insensitive)
        flags |= PCRE2_CASELESS;
    for (size_t i = 0; i < og.length; i++) {
        og_pattern *p = &og.patterns[i];
        if (!og.null_data && memchr(p->text, '\n', p->size))
            return og_error("line breaks require multiline search");
        if (p->size > (PTRDIFF_MAX - 40) / 2)
            return og_error("pattern too long");
        unsigned char *regex = malloc(2 * p->size + 40);
        if (!regex)
            return og_error("allocation failed");
        const char *left = og.word ? "(?<!\\w)(?:" : og.full ? "\\A(?:" : "";
        const char *right = og.word ? ")(?!\\w)" : og.full ? ")\\z" : "";
        size_t length = strlen(left);
        memcpy(regex, left, length);
        for (size_t j = 0; j < p->size; j++) {
            unsigned char c = p->text[j];
            if (og.fixed && c && strchr("^$\\.*+?()[]{}|", c))
                regex[length++] = '\\';
            regex[length++] = c;
        }
        memcpy(regex + length, right, strlen(right));
        int err;
        PCRE2_SIZE offset;
        p->code = pcre2_compile(regex, length + strlen(right), flags, &err, &offset, NULL);
        free(regex);
        if (!p->code) {
            unsigned char msg[256] = "invalid regular expression";
            pcre2_get_error_message(err, msg, sizeof msg);
            return og_error((char *)msg);
        }
        // The interpreter remains available when executable memory is disabled.
        (void)pcre2_jit_compile(p->code, PCRE2_JIT_COMPLETE);
        p->match = pcre2_match_data_create_from_pattern(p->code, NULL);
        if (!p->match)
            return og_error("allocation failed");
    }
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

static void og_prefix(o_bytes path, o_num number, o_num offset, int sep) {
    if (og.filename)
        og_path(path, sep);
    if (og.number) {
        o_put_num(number, 0);
        putchar_unlocked(sep);
    }
    if (og.offset) {
        o_put_num(offset, 0);
        putchar_unlocked(sep);
    }
}

static o_num o_search_file(o_bytes path) {
    if (!og.initialized)
        return og_error("call search_init first");
    if (!og.max || (og.quiet && og.hit))
        return 1;
    FILE *f = og_open(path);
    if (!f)
        return 2;
    if (f == stdin)
        path = O_BYTES("<stdin>");
    o_bool prior_error = og.failed;
    og.failed = 0;
    char *buf = NULL;
    size_t cap = 0;
    o_num count = 0, selected = 0, offset = 0, number = 0;
    while (selected < og.max) {
        ssize_t n = getdelim(&buf, &cap, og_delimiter(), f);
        if (n < 0) {
            if (!feof(f))
                og_error("input read failed");
            break;
        }
        o_bool terminated = buf[n - 1] == og_delimiter();
        o_bytes text = {(unsigned char *)buf, n - terminated};
        o_bytes line = text;
        if (og.crlf && terminated && line.n && line.p[line.n - 1] == '\r')
            line.n--;
        number++;
        og_pattern *match = og_find(line, 0);
        if (og.failed)
            break;
        if ((match != NULL) != og.invert) {
            selected++;
            if (og.quiet || og.mode == OG_FILES || og.mode == OG_WITHOUT)
                break;
            if (og.mode == OG_LINES) {
                og_prefix(path, number, offset, ':');
                o_put_bytes(text, 0);
                if (!terminated && og.crlf)
                    putchar_unlocked('\r');
                putchar_unlocked(og_delimiter());
            }
            count++;
            if (match && og.mode == OG_OCCURRENCES)
                while ((match = og_next(line, match))) {
                    if (!terminated && pcre2_get_ovector_pointer(match->match)[0] == line.n)
                        break;
                    count++;
                }
            if (og.failed)
                break;
        }
        offset += n;
    }
    free(buf);
    if (f != stdin)
        fclose(f);
    o_bool hit = og.mode == OG_WITHOUT ? !selected : selected != 0;
    o_num status = og.failed ? 2 : hit ? 0 : 1;
    if (!og.failed && !og.quiet) {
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

static o_num o_search_finish(void) {
    o_num status = og.quiet && og.hit ? 0 : og.failed ? 2 : og.hit ? 0 : 1;
    for (size_t i = 0; i < og.length; i++) {
        og_pattern *p = &og.patterns[i];
        free(p->text);
        pcre2_match_data_free(p->match);
        pcre2_code_free(p->code);
    }
    free(og.patterns);
    memset(&og, 0, sizeof og);
    return status;
}
