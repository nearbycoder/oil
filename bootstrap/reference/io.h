// Only used for the optional independent rebuild with Oil 0.1.
#include <errno.h>
static o_num o_exit_status(o_num n) {
    exit(n & 255);
}
static o_num o_try_input(o_bytes path) {
    char *p = strndup((const char *)path.p, path.n);
    if (!p) return ENOMEM;
    int fd = open(p, O_RDONLY | O_NOCTTY);
    int error = fd < 0 ? errno : 0;
    free(p);
    if (error) return error;
    if (dup2(fd, 0) < 0) error = errno;
    if (fd != 0) close(fd);
    if (!error) clearerr(stdin);
    return error;
}
static o_num o_is_arm64(void) {
#ifdef __aarch64__
    return 1;
#else
    return 0;
#endif
}
static o_num slots[4194304];
static o_num o_cell(o_num i) {
    if (i >= 4194304) o_fail("index out of bounds");
    return slots[i];
}
static o_num o_put_cell(o_num i, o_num x) {
    if (i >= 4194304) o_fail("index out of bounds");
    return slots[i] = x;
}
static o_num o_read_byte(void) {
    int n = getchar();
    if (ferror(stdin)) o_fail("read failed");
    return n < 0 ? 256 : n;
}
static o_num o_emit_byte(o_num n) {
    if (putchar(n & 255) < 0) o_fail("write failed");
    return 0;
}
static o_num o_fault(o_bytes msg, o_num pos) {
    fprintf(stderr, "%.*s at byte %llu\n", (int)msg.n, msg.p, pos);
    exit(2);
}
static o_num o_redirect(o_bytes path, o_num dest) {
    if (dest > 2 || memchr(path.p,0,path.n)) o_fail("invalid file");
    char *p = strndup((const char *)path.p, path.n);
    if (!p) o_fail("invalid path");
    int fd = open(p, dest ? O_CREAT|O_WRONLY|O_EXCL : O_RDONLY, dest == 2 ? 0666 : 0755);
    if (dest == 2) dest = 1;
    free(p);
    if (fd < 0 || dup2(fd, dest) < 0) o_fail("open failed");
    if (fd != (int)dest) close(fd);
    if (!dest) clearerr(stdin);
    return 0;
}
static o_num o_write_cells(o_num start, o_num count) {
    if (count > 4096 || start > 4194304 - count) o_fail("invalid output span");
    unsigned char bytes[4096];
    for (o_num i = 0; i < count; i++) bytes[i] = slots[start + i];
    if (fwrite(bytes, 1, count, stdout) != count) o_fail("write failed");
    return 0;
}
