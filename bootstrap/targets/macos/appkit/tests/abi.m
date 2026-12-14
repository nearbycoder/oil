// Independent SDK definitions for exercising the linked Oil object without
// creating a window. Clang checks these against the generated header.
#include <assert.h>
#include <limits.h>

static int calls;
static NSRect placed;

void oil_mac_v1_run(void) {
    assert(calls == 8);
    if (getenv("TEST_EXIT")) {
        oil_mac_v1_event(3, 0, 0, 0, 0);
        exit(11);
    }
    if (getenv("TEST_FAULT")) {
        oil_mac_v1_event(4, 0, 0, 0, UINT64_MAX);
        exit(12);
    }
    oil_mac_v1_event(1, 2, -7, -8, UINT64_MAX);
    assert(calls == 10 && NSEqualRects(placed, NSMakeRect(-7, -8, 302, 41)));
    puts("ABI passed");
}

void oil_mac_v1_window(const char *t, CGFloat w, CGFloat h) {
    assert(calls++ == 0 && !strcmp(t, "Oil app") && w == 412 && h == 240);
}

void oil_mac_v1_label(uint64_t i, const char *t, CGFloat f, bool bold) {
    assert(calls++ == 1 && i == 5 && !strcmp(t, "Label") && f == 23 && bold);
}

void oil_mac_v1_button(uint64_t i, const char *t, const char *k) {
    assert(calls++ == 2 && i == 6 && !strcmp(t, "Reset") && !strcmp(k, "r"));
}

void oil_mac_v1_text(uint64_t i, const char *t) {
    assert(calls++ == 3 && i == 5 && !strcmp(t, "Ready"));
}

void oil_mac_v1_clock(uint64_t i, uint64_t seconds) {
    assert(calls++ == 4 && i == 5 && seconds == 5400);
}

void oil_mac_v1_canvas(uint64_t i, const char *t) {
    assert(calls++ == 5 && i == 3 && !strcmp(t, "Canvas"));
}

void oil_mac_v1_timer(uint64_t ms) { assert(calls++ == 6 && ms == 123); }
void oil_mac_v1_enable(uint64_t i, bool b) { assert(calls++ == 7 && i == 6 && !b); }

void oil_mac_v1_place(uint64_t i, NSRect f) {
    assert(calls++ == 8 && i == 2);
    // Re-enter before the first callback returns. The nested invocation
    // sees the same workspace and returns to the original foreign frame.
    oil_mac_v1_event(2, i, INT64_MIN, INT64_MAX, 123456789);
    placed = f;
}

NSRect oil_mac_v1_frame(uint64_t i) {
    assert(i == 2);
    return NSMakeRect(-7.375, -7.625, 301.75, 41.125);
}

bool oil_mac_v1_focus(uint64_t i) { return i != 0; }
CGFloat oil_mac_v1_scale(void) { return 1.5; }

bool oil_mac_v1_pixels(uint64_t i, uint64_t j, uint64_t width, uint64_t height,
                       const uint64_t *p) {
    assert(calls++ == 9 && i == 3 && j == 84 && width == 1 && height == 1);
    return p[j] == 123456789;
}

void oil_mac_v1_close(void) { exit(13); }

void oil_mac_v1_panel(uint64_t i, const char *t, CGFloat w, CGFloat h) {
    assert(i == 20 && !strcmp(t, "Mini") && w == 120 && h == 64);
}

void oil_mac_v1_status(uint64_t i, const char *t, CGFloat w, CGFloat h) {
    assert(i == 10 && !strcmp(t, "Menu") && w == 200 && h == 152);
}

void oil_mac_v1_show(uint64_t i, bool b) { assert(i == 20 && b); }
bool oil_mac_v1_visible(uint64_t i) { assert(i == 20); return true; }
void oil_mac_v1_attach(uint64_t i, uint64_t j) { assert(i == 21 && j == 20); }
void oil_mac_v1_field(uint64_t i, const char *t) { assert(i == 21 && !strcmp(t, "Task")); }
void oil_mac_v1_keep_alive(bool b) { assert(b); }
void oil_mac_v1_slider(uint64_t i, const char *t, uint64_t start, uint64_t end, uint64_t current) {
    assert(i == 13 && !strcmp(t, "Volume") && start == 2 && end == UINT32_MAX && current == 50);
}
void oil_mac_v1_set_value(uint64_t i, uint64_t v) { assert(i == 13 && v == 129); }
uint64_t oil_mac_v1_value(uint64_t i) { assert(i == 13); return 129; }
uint64_t oil_mac_v1_input_size(uint64_t i) { assert(i == 21); return 4; }
const char *oil_mac_v1_input(uint64_t i, uint64_t *arena) {
    assert(i == 21 && *arena == 2);
    char *dst = (char *)(arena + 1) + *arena;
    memcpy(dst, "task", 5);
    *arena += 5;
    return dst;
}
