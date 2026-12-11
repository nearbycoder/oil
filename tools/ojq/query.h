// A single jq session belongs to one CLI invocation. Queue input filenames
// before execution so jq's input and inputs can cross file boundaries.
#ifndef OIL_JQ_QUERY_H
#define OIL_JQ_QUERY_H
#include <jq.h>
#include <limits.h>

static struct {
    jq_state *vm;
    jq_util_input_state *input;
    int supplied, last, error;
    o_bool exit_status;
} oq;

static char *oq_cstring(o_bytes text) {
    if (text.n > INT_MAX || memchr(text.p, 0, text.n))
        return NULL;
    return strndup((const char *)text.p, text.n);
}

static o_num oq_error(int code, const char *message) {
    fprintf(stderr, "ojq: %s\n", message);
    return oq.error = code;
}

static o_num o_jq_option(o_bytes name, o_bytes key, o_bytes value) {
    (void)key;
    (void)value;
    if (oq.vm)
        return oq_error(2, "cannot set options after compilation");
    if (o_equal(name, O_BYTES("exit-status")))
        oq.exit_status = 1;
    else
        return oq_error(2, "unknown option");
    return 0;
}

static o_num o_jq_init(o_bytes filter) {
    if (oq.error)
        return oq.error;
    if (oq.vm)
        return oq_error(2, "filter already compiled");
    char *source = oq_cstring(filter);
    if (!source)
        return oq_error(2, "invalid filter string");
    oq.last = 4;
    oq.vm = jq_init();
    int compiled = oq.vm && jq_compile(oq.vm, source);
    free(source);
    if (!compiled)
        return oq.error = oq.vm ? 3 : 2;
    oq.input = jq_util_input_init(NULL, NULL);
    jq_util_input_set_parser(oq.input, jv_parser_new(0), 0);
    jq_set_input_cb(oq.vm, jq_util_input_next_input_cb, oq.input);
    return 0;
}

static o_num o_jq_input(o_bytes path) {
    if (!oq.input)
        return oq_error(2, "no compiled filter");
    char *filename = oq_cstring(path);
    if (!filename)
        return oq_error(2, "invalid input filename");
    jq_util_input_add_input(oq.input, filename);
    free(filename);
    oq.supplied = 1;
    return 0;
}

static int oq_run(jv doc) {
    jq_start(oq.vm, doc, 0);
    for (;;) {
        jv value = jq_next(oq.vm);
        if (!jv_is_valid(value)) {
            if (jv_invalid_has_msg(jv_copy(value))) {
                jv message = jv_invalid_get_msg(value);
                fputs("ojq: error: ", stderr);
                if (jv_get_kind(message) == JV_KIND_STRING) {
                    fputs(jv_string_value(message), stderr);
                    jv_free(message);
                } else {
                    jv_dumpf(message, stderr, 0);
                }
                fputc('\n', stderr);
                return 5;
            }
            jv_free(value);
            return 0;
        }
        jv_kind kind = jv_get_kind(value);
        oq.last = kind == JV_KIND_FALSE || kind == JV_KIND_NULL;
        jv_dumpf(value, stdout, JV_PRINT_INDENT_FLAGS(2));
        if (putchar('\n') == EOF || ferror(stdout))
            return oq_error(2, "write failed");
    }
}

static o_num o_jq_finish(void) {
    int status = oq.error;
    if (!status && !oq.input)
        status = oq_error(2, "no compiled filter");
    if (!status && !oq.supplied)
        status = o_jq_input(O_BYTES("-"));
    if (!status) {
        for (;;) {
            jv doc = jq_util_input_next_input(oq.input);
            if (!jv_is_valid(doc)) {
                if (jv_invalid_has_msg(jv_copy(doc))) {
                    jv message = jv_invalid_get_msg(doc);
                    fprintf(stderr, "ojq: parse error: %s\n", jv_string_value(message));
                    jv_free(message);
                    status = 5;
                } else {
                    jv_free(doc);
                }
                break;
            }
            status = oq_run(doc);
            if (oq.error || jq_halted(oq.vm))
                break;
        }
        if (jq_util_input_errors(oq.input))
            status = 2;
        if (status == 0 && oq.exit_status)
            status = oq.last;
    }
    if (oq.vm)
        jq_teardown(&oq.vm);
    if (oq.input)
        jq_util_input_free(&oq.input);
    memset(&oq, 0, sizeof oq);
    return status;
}
#endif
