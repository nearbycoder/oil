// Generate camera.h and camera.o from lib/camera.oil. See docs/native-objects.md.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "camera.h"

int main(void) {
    // This host uses binary32 for float. Copy the bits before widening.
    static_assert(sizeof(float) == sizeof(uint32_t), "expected a 32-bit float");
    const float progress = 0.25f;
    uint32_t bits;
    memcpy(&bits, &progress, sizeof bits);
    if (bits != UINT32_C(1048576000)) return 1;

    const uint64_t result = oil_camera_ease(bits);
    if (result > UINT32_MAX) return 1;
    bits = (uint32_t)result;
    float position;
    memcpy(&position, &bits, sizeof position);
    printf("%.5f\n", position);
    return 0;
}
