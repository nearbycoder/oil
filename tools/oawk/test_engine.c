// Standalone host ABI probe. No compiler changes are necessary.
#define _GNU_SOURCE
#include <stdint.h>
#include <string.h>

#include "../../runtime/core.h"
#include "engine.h"
static o_bytes arg(const char *a) { return (o_bytes){(const unsigned char *)a, strlen(a)}; }
int main(int argc, char **argv) {
    int i = 1, has_program = 0;
    while (i + 1 < argc && argv[i][0] == '-' && argv[i][1]) {
        if (!strcmp(argv[i], "--csv") || !strcmp(argv[i], "-k")) {
            if (o_awk_option(O_BYTES("k"), O_BYTES("")))
                return o_awk_finish();
            i++;
            continue;
        }
        if (!strcmp(argv[i], "--characters-as-bytes") || !strcmp(argv[i], "-b")) {
            if (o_awk_option(O_BYTES("b"), O_BYTES("")))
                return o_awk_finish();
            i++;
            continue;
        }
        if (!strcmp(argv[i], "--non-decimal-data") || !strcmp(argv[i], "-n")) {
            if (o_awk_option(O_BYTES("n"), O_BYTES("")))
                return o_awk_finish();
            i++;
            continue;
        }
        int exec = !strcmp(argv[i], "-E");
        has_program |= !strcmp(argv[i], "-f") || !strcmp(argv[i], "-e") || exec;
        if (o_awk_option(arg(argv[i] + 1), arg(argv[i + 1])))
            return o_awk_finish();
        i += 2;
        if (exec)
            break;
    }
    if (i == argc && !has_program)
        return 2;
    o_bytes program = has_program ? O_BYTES("") : arg(argv[i++]);
    while (i < argc)
        if (o_awk_operand(arg(argv[i++])))
            return o_awk_finish();
    if (o_awk_init(program))
        return o_awk_finish();
    int status = o_awk_inputs();
    int result = o_awk_finish();
    return result ? result : status;
}
