// Standalone host ABI probe. No compiler changes are necessary.
#define _GNU_SOURCE
#include <stdint.h>
#include <string.h>

#include "../../runtime/core.h"
#include "engine.h"
static o_bytes arg(const char *a) { return (o_bytes){(const unsigned char *)a, strlen(a)}; }
int main(int argc, char **argv) {
    int i = 1, status = 0, from_file = 0;
    while (i + 1 < argc && argv[i][0] == '-' && argv[i][1]) {
        from_file |= !strcmp(argv[i], "-f");
        if (o_awk_option(arg(argv[i] + 1), arg(argv[i + 1])))
            return o_awk_finish();
        i += 2;
    }
    if (i == argc && !from_file)
        return 2;
    if (o_awk_init(from_file ? O_BYTES("") : arg(argv[i++])))
        return o_awk_finish();
    if (i == argc)
        status = o_awk_input(O_BYTES("-"));
    while (!status && i < argc)
        status = o_awk_input(arg(argv[i++]));
    int result = o_awk_finish();
    return result ? result : status;
}
