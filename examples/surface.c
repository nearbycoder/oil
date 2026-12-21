// Generate surface.h and surface.o together. See docs/native-objects.md.
#include <inttypes.h>
#include <stdio.h>
#include "surface.h"

static int is_neutral(const oilc_result_surface *s) {
    return s->field_red == 128 && s->field_green == 128 && s->field_blue == 128 &&
           s->field_roughness == 500 && s->field_metallic == 0;
}

int main(void) {
    oilc_result_surface rec;
    const uint8_t blue[] = {'b', 'l', 'u', 'e'};
    const uint8_t unknown[] = {'b', 'l', 'u', 'e', 0};

    // An unknown name is a successful lookup of the neutral material.
    if (!oil_surface(unknown, sizeof unknown, &rec, sizeof rec) || !is_neutral(&rec)) return 1;

    // Rejected calls leave the previous result untouched.
    if (oil_surface(NULL, 1, &rec, sizeof rec) || !is_neutral(&rec)) return 1;
    if (oil_surface(blue, sizeof blue, &rec, sizeof rec - 1) || !is_neutral(&rec)) return 1;

    if (!oil_surface(blue, sizeof blue, &rec, sizeof rec)) return 1;
    printf("%" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
           rec.field_red, rec.field_green, rec.field_blue, rec.field_roughness, rec.field_metallic);
    return 0;
}
