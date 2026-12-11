// Single-source projection stream. Send long records spanning reads and
// syntax outside the scanner's subset to libjq without modifying the bytes.
#ifndef OIL_JQ_STREAM_H
#define OIL_JQ_STREAM_H

typedef struct {
    jv_parser *parser;
    size_t skipped;
    o_bool partial;
    int status;
} oq_reader;

static o_bool oq_parse_chunk(oq_reader *r, const unsigned char *p, size_t len) {
    if (!r->parser)
        r->parser = jv_parser_new(0);
    // Keep libjq's parse coordinates and beginning-of-stream BOM detection
    // correct without reparsing documents already emitted.
    static const char lines[4096] = {[0 ... 4095] = '\n'};
    while (r->skipped) {
        size_t n = r->skipped < sizeof lines ? r->skipped : sizeof lines;
        jv_parser_set_buf(r->parser, lines, (int)n, 1);
        jv_free(jv_parser_next(r->parser));
        r->skipped -= n;
    }
    jv_parser_set_buf(r->parser, (const char *)p, (int)len, len != 0);
    r->partial = 1;
    for (;;) {
        jv doc = jv_parser_next(r->parser);
        if (!jv_is_valid(doc)) {
            if (jv_invalid_has_msg(jv_copy(doc))) {
                r->status = oq_parse_error(doc);
                return 0;
            }
            jv_free(doc);
            return 1;
        }
        r->status = oq_run(doc);
        if (oq.error)
            return 0;
        // Resume scanning only after a complete value followed exclusively
        // by whitespace. A second value may have started on this same line.
        const unsigned char *end = p + len;
        int remaining = jv_parser_remaining(r->parser);
        r->partial = !len || end[-1] != '\n' ||
                     (remaining && oq_space(end - remaining) != end - 1);
    }
}

static const unsigned char *oq_project_line(const unsigned char *p, oq_match *match) {
    p = oq_space(p);
    if (*p != '{' && *p != '[')
        return NULL;
    match->value = oq_missing;
    p = oq_container(p, oq.steps, 0, match);
    if (!p)
        return NULL;
    p = oq_space(p);
    return *p == '\n' ? p + 1 : NULL;
}

// Coalesce short scalar results without a stdio call per field. Flush
// before handing a row to libjq so mixed inputs stay in document order.
typedef struct {
    unsigned char data[16384];
    size_t used;
} oq_output;

static inline int oq_drain(oq_output *out) {
    if (out->used && fwrite_unlocked(out->data, 1, out->used, stdout) != out->used)
        return oq_error(2, "write failed");
    out->used = 0;
    return 0;
}

static inline int oq_emit(oq_output *out, o_bytes text) {
    if (text.n >= sizeof out->data - out->used) {
        if (oq_drain(out))
            return oq.error;
        if (text.n >= sizeof out->data) {
            fwrite_unlocked(text.p, 1, text.n, stdout);
            return oq_end_output();
        }
    }
    memcpy(out->data + out->used, text.p, text.n);
    out->used += text.n;
    if (oq.nul || !oq.join)
        out->data[out->used++] = oq.nul ? 0 : '\n';
    return 0;
}

static int oq_stream(void) {
    o_bool named = strcmp(oq.filename, "-") != 0;
    int fd = STDIN_FILENO;
    if (named) {
        fd = open(oq.filename, O_RDONLY | O_CLOEXEC);
        if (fd < 0) {
            fprintf(stderr, "jq: error: Could not open file %s: %s\n", oq.filename, strerror(errno));
            return 2;
        }
    }
    // jq 1.8 counts the input line before evaluating the values returned
    // by each fgets(..., 4096 - 4, ...). Mirror that increment on fallback
    // so diagnostics also agree for multiple values on very long lines.
    enum { BLOCK = 128 * 1024, JQ_CHUNK = 4096 - 4 - 1 };
    unsigned char *buf = o_resize(NULL, BLOCK + OQ_PADDING);
    oq_reader r = {0};
    oq_output out;
    out.used = 0;
    oq_match match = {.decoded = jv_invalid(), .raw = oq.raw_output, .nul = oq.nul};
    size_t carry = 0;
    for (;;) {
        ssize_t n = read(fd, buf + carry, BLOCK - carry);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            fprintf(stderr, "ojq: error: %s\n", strerror(errno));
            r.status = 2;
            break;
        }
        memset(buf + carry + n, 0, OQ_PADDING);
        const unsigned char *p = buf, *end = buf + carry + n;
        while (p < end) {
            const unsigned char *after = r.partial ? NULL : oq_project_line(p, &match);
            if (after) {
                oq.last = match.value.falsy;
                r.status = oq_emit(&out, match.value.text);
                if (r.status)
                    goto done;
                ++r.skipped;
                ++oq.line;
                p = after;
                continue;
            }
            if (oq_drain(&out)) {
                r.status = oq.error;
                goto done;
            }
            size_t chunk = end - p < JQ_CHUNK ? end - p : JQ_CHUNK;
            const unsigned char *nl = memchr(p, '\n', chunk);
            if (!nl && chunk < JQ_CHUNK && n)
                break;
            const unsigned char *stop = nl ? nl + 1 : p + chunk;
            oq.line += nl != NULL;
            if (!oq_parse_chunk(&r, p, stop - p))
                goto done;
            p = stop;
        }
        if (oq_drain(&out)) {
            r.status = oq.error;
            break;
        }
        if (!n) {
            if (r.partial)
                oq_parse_chunk(&r, end, 0);
            break;
        }
        // Retain a short tail across reads. Longer lines are streamed to
        // the parser in chunks, with no limit on the size of a record.
        carry = end - p;
        if (carry)
            memmove(buf, p, carry);
    }
done:
    jv_free(match.decoded);
    if (r.parser)
        jv_parser_free(r.parser);
    free(buf);
    if (named)
        close(fd);
    return r.status;
}
#endif
