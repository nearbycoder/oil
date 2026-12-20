// Generate cut.h and cut.o from the same Oil module. See docs/native-objects.md.
#include <inttypes.h>
#include <stdio.h>
#include "cut.h"

int main(void) {
    const uint64_t first = 96, cut = 201, end = 228;
    const uint8_t name[] = {'c', 'h', 'a', 's', 'e'};
    if (oil_camera_id(name, sizeof name) != 1) return 1;
    if (!oil_valid_cut(first, cut, end)) return 1;
    printf("%" PRIu64 "\n", oil_dirty_frames(first, end));
    return 0;
}
