#include <stdint.h>
#include <stdio.h>

extern int nest_dot32(const int8_t *, const int8_t *);

int main(void) {
    int8_t x[32], y[32];
    uint32_t state = 123;
    for (int k = 0; k < 1024; k++) {
        int expected = 0;
        for (int i = 0; i < 32; i++) {
            state = 1664525u * state + 1013904223u;
            x[i] = k < 2 ? -128 : (int)(state >> 24) - 128;
            y[i] = k < 2 ? (k ? 127 : -128) : (int)((state >> 16) & 255) - 128;
            expected += x[i] * y[i];
        }
        int actual = nest_dot32(x, y);
        if (actual != expected) {
            fprintf(stderr, "block %d: expected %d, got %d\n", k, expected, actual);
            return 1;
        }
    }
    puts("1024 signed dot products matched");
    return 0;
}