// Recording host for main.oil. NUL separators preserve arbitrary argv bytes.
static void trace_field(o_bytes field) {
    fwrite(field.p, 1, field.n, stderr);
    fputc(0, stderr);
}

static o_num trace_status(const char *stage) {
    const char *status = getenv(stage);
    return status ? strtoull(status, NULL, 10) : 0;
}

static o_num o_fd_option(o_bytes name, o_bytes value) {
    trace_field(O_BYTES("option"));
    trace_field(name);
    trace_field(value);
    return trace_status("OFD_TEST_OPTION");
}

static o_num o_fd_pattern(o_bytes pattern) {
    trace_field(O_BYTES("pattern"));
    trace_field(pattern);
    return trace_status("OFD_TEST_PATTERN");
}

static o_num o_fd_input(o_bytes root) {
    trace_field(O_BYTES("root"));
    trace_field(root);
    return trace_status("OFD_TEST_ROOT");
}

static o_num o_fd_finish(void) {
    trace_field(O_BYTES("finish"));
    return trace_status("OFD_TEST_FINISH");
}
