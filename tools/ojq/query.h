// A single jq session belongs to one CLI invocation. Queue input filenames
// before execution so jq's input and inputs can cross file boundaries.
#ifndef OIL_JQ_QUERY_H
#define OIL_JQ_QUERY_H
#include <jq.h>
#include <limits.h>
#include "projection.h"

static struct {
    jq_state *vm;
    jq_util_input_state *input;
    jv named, positional, libraries;
    char *script;
    char *projection, *filename;
    oq_step steps[OQ_MAX_DEPTH + 1];
    size_t line;
    o_bool ready;
    int supplied, last, error;
    int parsing, printing, indent, color, trace;
    o_bool exit_status, raw_input, raw_output, null_input, slurp, join, nul, unbuffered;
    o_bool indent_set, disassemble;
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

static o_num oq_usage(void) {
    fputs("Use ojq --help for help with command-line options,\n"
          "or see the jq manpage, or online docs at https://jqlang.org\n", stderr);
    return oq.error = 2;
}

static o_num o_jq_unknown(o_bytes option, o_bool abbreviated) {
    fputs(abbreviated ? "ojq: Unknown option -" : "ojq: Unknown option --", stderr);
    fwrite(option.p, 1, option.n, stderr);
    fputc('\n', stderr);
    return oq_usage();
}

static o_num o_jq_missing(o_bytes name) {
    if (o_equal(name, O_BYTES("library-path")))
        fputs("-L takes a parameter: (e.g. -L /search/path or -L/search/path)\n", stderr);
    else if (o_equal(name, O_BYTES("indent")))
        fputs("ojq: --indent takes one parameter\n", stderr);
    else if (o_equal(name, O_BYTES("from-file")))
        fputs("ojq: --from-file requires a filter filename\n", stderr);
    else {
        const char *type = o_equal(name, O_BYTES("arg")) ? "value" :
                           o_equal(name, O_BYTES("argjson")) ? "text" : "filename";
        fputs("ojq: --", stderr);
        fwrite(name.p, 1, name.n, stderr);
        fputs(" takes two parameters (e.g. --", stderr);
        fwrite(name.p, 1, name.n, stderr);
        fprintf(stderr, " varname %s)\n", type);
    }
    return oq_usage();
}

// Consume libjq's failure while preserving its filename or parser position.
static o_num oq_load_error(jv failure) {
    jv message = jv_invalid_get_msg(failure);
    fputs(jv_get_kind(message) == JV_KIND_STRING ? jv_string_value(message) :
                                                   "could not load file", stderr);
    fputc('\n', stderr);
    jv_free(message);
    return oq.error = 2;
}

static void oq_prepare(void) {
    if (!oq.ready) {
        oq.named = jv_object();
        oq.positional = jv_array();
        oq.libraries = jv_array();
        oq.ready = 1;
    }
}

static jv oq_text(o_bytes bytes) { return jv_string_sized((const char *)bytes.p, (int)bytes.n); }

static jv oq_file(o_bytes path, int raw) {
    char *name = oq_cstring(path);
    if (!name)
        return jv_invalid();
    jv data = jv_load_file(name, raw);
    free(name);
    return data;
}

static o_num o_jq_option(o_bytes name, o_bytes key, o_bytes value) {
    oq_prepare();
    if (name.n > INT_MAX || key.n > INT_MAX || value.n > INT_MAX)
        return oq_error(2, "argument too long");
    if (oq.vm)
        return oq_error(2, "cannot set options after compilation");
#define OQ_IS(option) o_equal(name, O_BYTES(option))
    if (OQ_IS("exit-status"))
        oq.exit_status = 1;
    else if (OQ_IS("null-input"))
        oq.null_input = 1;
    else if (OQ_IS("raw-input"))
        oq.raw_input = 1;
    else if (OQ_IS("slurp"))
        oq.slurp = 1;
    else if (OQ_IS("stream"))
        oq.parsing |= JV_PARSE_STREAMING;
    else if (OQ_IS("stream-errors"))
        oq.parsing |= JV_PARSE_STREAMING | JV_PARSE_STREAM_ERRORS;
    else if (OQ_IS("debug-trace"))
        oq.trace |= JQ_DEBUG_TRACE;
    else if (OQ_IS("debug-trace=all"))
        oq.trace |= JQ_DEBUG_TRACE_ALL;
    else if (OQ_IS("debug-dump-disasm"))
        oq.disassemble = 1;
    else if (OQ_IS("seq"))
        oq.parsing |= JV_PARSE_SEQ;
    else if (OQ_IS("raw-output"))
        oq.raw_output = 1;
    else if (OQ_IS("raw-output0"))
        oq.nul = oq.raw_output = 1;
    else if (OQ_IS("join-output"))
        oq.join = oq.raw_output = 1;
    else if (OQ_IS("unbuffered"))
        oq.unbuffered = 1;
    else if (OQ_IS("sort-keys"))
        oq.printing |= JV_PRINT_SORTED;
    else if (OQ_IS("ascii-output"))
        oq.printing |= JV_PRINT_ASCII;
    else if (OQ_IS("color-output"))
        oq.color = oq.color < 0 ? -1 : 1;
    else if (OQ_IS("monochrome-output"))
        oq.color = -1;
    else if (OQ_IS("compact") || OQ_IS("compact-output")) {
        oq.indent = 0;
        oq.indent_set = 1;
    } else if (OQ_IS("tab") || (OQ_IS("indent") && o_equal(value, O_BYTES("-1")))) {
        oq.indent = JV_PRINT_PRETTY | JV_PRINT_TAB;
        oq.indent_set = 1;
    } else if (OQ_IS("indent")) {
        o_num spaces = o_decimal_or(value, 8);
        if (spaces > 7) {
            fputs("ojq: --indent takes a number between -1 and 7\n", stderr);
            return oq_usage();
        }
        oq.indent = JV_PRINT_INDENT_FLAGS((int)spaces);
        oq.indent_set = 1;
    } else if (OQ_IS("from-file")) {
        free(oq.script);
        oq.script = oq_cstring(value);
        if (!oq.script)
            return oq_error(2, "invalid script path");
    } else if (OQ_IS("library-path")) {
        oq.libraries = jv_array_append(oq.libraries, oq_text(value));
    } else if (OQ_IS("arg") || OQ_IS("argjson") || OQ_IS("args") || OQ_IS("jsonargs") ||
               OQ_IS("rawfile") || OQ_IS("slurpfile")) {
        int positional = OQ_IS("args") || OQ_IS("jsonargs");
        if (!positional && jv_object_has(jv_copy(oq.named), oq_text(key)))
            return 0;
        jv data;
        if (OQ_IS("argjson") || OQ_IS("jsonargs"))
            data = jv_parse_sized((const char *)value.p, (int)value.n);
        else if (OQ_IS("rawfile") || OQ_IS("slurpfile"))
            data = oq_file(value, OQ_IS("rawfile"));
        else
            data = oq_text(value);
        if (!jv_is_valid(data)) {
            if (OQ_IS("rawfile") || OQ_IS("slurpfile")) {
                fprintf(stderr, "ojq: Bad JSON in --%.*s %.*s %.*s: ",
                        (int)name.n, name.p, (int)key.n, key.p, (int)value.n, value.p);
                return oq_load_error(data);
            }
            jv_free(data);
            fprintf(stderr, "ojq: invalid JSON text passed to --%.*s\n", (int)name.n, name.p);
            return oq_usage();
        }
        if (positional)
            oq.positional = jv_array_append(oq.positional, data);
        else
            oq.named = jv_object_set(oq.named, oq_text(key), data);
    } else
        return o_jq_unknown(name, 0);
#undef OQ_IS
    return 0;
}

static void oq_debug(void *context, jv value) {
    (void)context;
    int flags = oq.printing & (JV_PRINT_ASCII | JV_PRINT_SORTED | JV_PRINT_COLOR);
    jv_dumpf(JV_ARRAY(jv_string("DEBUG:"), value), stderr, flags);
    fputc('\n', stderr);
}

static void oq_stderr(void *context, jv value) {
    (void)context;
    if (jv_get_kind(value) == JV_KIND_STRING) {
        fwrite(jv_string_value(value), 1, jv_string_length_bytes(jv_copy(value)), stderr);
        jv_free(value);
    } else {
        jv_dumpf(value, stderr, 0);
    }
}

static int oq_halt_status(void) {
    jv code = jq_get_exit_code(oq.vm);
    jv message = jq_get_error_message(oq.vm);
    int status = 0;
    if (jv_get_kind(code) == JV_KIND_NUMBER) {
        double n = jv_number_value(code);
        // Convert only in range, including for NaN and infinity. Shell exit
        // codes retain the low eight bits of the magnitude.
        if ((n >= 0 || oq.exit_status) && n >= -INT_MAX && n <= INT_MAX)
            status = abs((int)n) & 255;
    }
    jv_free(code);
    jv_kind kind = jv_get_kind(message);
    if (kind == JV_KIND_STRING) {
        oq_stderr(NULL, message);
    } else if (kind != JV_KIND_INVALID && kind != JV_KIND_NULL) {
        jv_dumpf(message, stderr, 0);
        fputc('\n', stderr);
    } else {
        jv_free(message);
    }
    return status;
}

static o_num o_jq_init(o_bytes filter) {
    if (oq.error)
        return oq.error;
    if (oq.vm)
        return oq_error(2, "filter already compiled");
    oq_prepare();
    oq.last = 4;
    oq.vm = jq_init();
    if (!oq.vm)
        return oq_error(2, "could not initialize query engine");
    const char *colors = getenv("JQ_COLORS");
    if (colors && !jq_set_colors(colors))
        fputs("Failed to set $JQ_COLORS\n", stderr);
    if (!jv_array_length(jv_copy(oq.libraries))) {
        oq.libraries = jv_array_append(oq.libraries, jv_string("~/.jq"));
        oq.libraries = jv_array_append(oq.libraries, jv_string("$ORIGIN/../lib/jq"));
        oq.libraries = jv_array_append(oq.libraries, jv_string("$ORIGIN/../lib"));
    }
    jq_set_attr(oq.vm, jv_string("JQ_LIBRARY_PATH"), jv_copy(oq.libraries));
    char *origin = realpath("/proc/self/exe", NULL);
    if (origin) {
        char *slash = strrchr(origin, '/');
        if (slash && slash != origin)
            *slash = 0;
        jq_set_attr(oq.vm, jv_string("JQ_ORIGIN"), jv_string(origin));
        free(origin);
    }
    char *program = realpath(oq.script ? oq.script : ".", NULL);
    if (program) {
        char *slash = strrchr(program, '/');
        if (oq.script && slash)
            slash[slash == program] = 0;
        jq_set_attr(oq.vm, jv_string("PROGRAM_ORIGIN"), jv_string(program));
        free(program);
    }
    char *source;
    if (oq.script) {
        jv script = jv_load_file(oq.script, 1);
        if (!jv_is_valid(script)) {
            fputs("ojq: ", stderr);
            return oq_load_error(script);
        }
        o_bytes text = oq_view(script);
        if (memchr(text.p, 0, text.n)) {
            jv_free(script);
            return oq_error(2, "program file contains NUL bytes");
        }
        source = oq_cstring(text);
        jv_free(script);
    } else {
        source = oq_cstring(filter);
    }
    if (!source)
        return oq_error(2, "could not load filter");
    jv args = JV_OBJECT(jv_string("positional"), jv_copy(oq.positional), jv_string("named"),
                        jv_copy(oq.named));
    jv vars = jv_object_set(jv_copy(oq.named), jv_string("ARGS"), args);
    int compiled = jq_compile_args(oq.vm, source, vars);
    if (!compiled) {
        free(source);
        return oq.error = 3;
    }
    if (oq.disassemble) {
        jq_dump_disassembly(oq.vm, 0);
        putchar_unlocked('\n');
    }
    oq.input = jq_util_input_init(NULL, NULL);
    jq_util_input_set_parser(oq.input, oq.raw_input ? NULL : jv_parser_new(oq.parsing), oq.slurp);
    oq.printing |= oq.indent_set ? oq.indent : JV_PRINT_INDENT_FLAGS(2);
    const char *no_color = getenv("NO_COLOR");
    if (oq.color > 0 || (!oq.color && isatty(STDOUT_FILENO) && !(no_color && *no_color)))
        oq.printing |= JV_PRINT_COLOR;
    if (!oq.trace && !oq.raw_input && !oq.null_input && !oq.slurp && !oq.parsing &&
        !oq.unbuffered && !(oq.printing & (JV_PRINT_ASCII | JV_PRINT_COLOR)) &&
        oq_projection(source, oq.steps))
        oq.projection = source;
    else
        free(source);
    jq_set_debug_cb(oq.vm, oq_debug, NULL);
    jq_set_stderr_cb(oq.vm, oq_stderr, NULL);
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
    // Keep libjq in charge of multiple files, including joins across file boundaries.
    if (oq.projection && !oq.supplied)
        oq.filename = filename;
    else {
        free(filename);
        free(oq.filename);
        oq.filename = NULL;
    }
    oq.supplied = 1;
    return 0;
}

static int oq_end_output(void) {
    if (oq.nul || !oq.join)
        putchar_unlocked(oq.nul ? '\0' : '\n');
    if ((oq.unbuffered && fflush(stdout)) || ferror_unlocked(stdout))
        return oq_error(2, "write failed");
    return 0;
}

// Output errors and filter exceptions share jq's input position, even in a
// file that switches between direct projection and ordinary evaluation.
static int oq_runtime_error(jv message) {
    jv at;
    if (oq.filename) {
        const char *name = strcmp(oq.filename, "-") ? oq.filename : "<stdin>";
        at = jv_string_fmt("%s:%zu", name, oq.line);
    } else
        at = jq_util_input_get_position(oq.vm);
    fprintf(stderr, "ojq: error (at %s)%s: ",
            jv_get_kind(at) == JV_KIND_STRING ? jv_string_value(at) : "<unknown>",
            jv_get_kind(message) == JV_KIND_STRING ? "" : " (not a string)");
    jv_free(at);
    if (jv_get_kind(message) == JV_KIND_STRING) {
        fputs(jv_string_value(message), stderr);
        jv_free(message);
    } else {
        jv_dumpf(message, stderr, 0);
    }
    fputc('\n', stderr);
    return 5;
}

static int oq_run(jv doc) {
    jq_start(oq.vm, doc, oq.trace);
    for (;;) {
        jv value = jq_next(oq.vm);
        if (!jv_is_valid(value)) {
            if (jq_halted(oq.vm)) {
                jv_free(value);
                return oq_halt_status();
            }
            if (jv_invalid_has_msg(jv_copy(value)))
                return oq_runtime_error(jv_invalid_get_msg(value));
            jv_free(value);
            return 0;
        }
        jv_kind kind = jv_get_kind(value);
        oq.last = kind == JV_KIND_FALSE || kind == JV_KIND_NULL;
        if (oq.raw_output && kind == JV_KIND_STRING) {
            size_t n = jv_string_length_bytes(jv_copy(value));
            if (oq.printing & JV_PRINT_ASCII) {
                jv_dumpf(value, stdout, JV_PRINT_ASCII);
            } else if (oq.nul && memchr(jv_string_value(value), 0, n)) {
                jv_free(value);
                return oq_runtime_error(
                    jv_string("Cannot dump a string containing NUL with --raw-output0 option"));
            } else {
                fwrite_unlocked(jv_string_value(value), 1, n, stdout);
                jv_free(value);
            }
        } else {
            if (oq.parsing & JV_PARSE_SEQ)
                putchar_unlocked(0x1e);
            jv_dumpf(value, stdout, oq.printing);
        }
        if (oq_end_output())
            return oq.error;
    }
}

static int oq_parse_error(jv doc) {
    jv message = jv_invalid_get_msg(doc);
    fprintf(stderr, "ojq: %sparse error: %s\n",
            (oq.parsing & JV_PARSE_SEQ) ? "ignoring " : "", jv_string_value(message));
    jv_free(message);
    return 5;
}

static int oq_inputs(void) {
    int status = 0;
    while (!jq_util_input_errors(oq.input)) {
        jv doc = oq.null_input ? jv_null() : jq_util_input_next_input(oq.input);
        if (!jv_is_valid(doc)) {
            if (jv_invalid_has_msg(jv_copy(doc))) {
                int error = oq_parse_error(doc);
                if (oq.parsing & JV_PARSE_SEQ)
                    continue;
                status = error;
            } else {
                jv_free(doc);
            }
            break;
        }
        status = oq_run(doc);
        if (oq.null_input || oq.error || jq_halted(oq.vm))
            break;
    }
    return jq_util_input_errors(oq.input) ? 2 : status;
}

#include "stream.h"

static o_num o_jq_finish(void) {
    int status = oq.error;
    if (!status && !oq.input)
        status = oq_error(2, "no compiled filter");
    if (!status && !oq.supplied)
        status = o_jq_input(O_BYTES("-"));
    if (!status) {
        status = oq.filename ? oq_stream() : oq_inputs();
        if (status == 0 && oq.exit_status && !jq_halted(oq.vm))
            status = oq.last;
    }
    if (fflush(stdout) || ferror(stdout))
        status = 2;
    if (oq.vm)
        jq_teardown(&oq.vm);
    if (oq.input)
        jq_util_input_free(&oq.input);
    if (oq.ready) {
        jv_free(oq.named);
        jv_free(oq.positional);
        jv_free(oq.libraries);
    }
    free(oq.script);
    free(oq.projection);
    free(oq.filename);
    memset(&oq, 0, sizeof oq);
    return status;
}
#endif
