/*
 * fast_rotate.c - Fast 90° rotation blit.
 * rotate_cw90: src(1280x800) -> dst(800x1280), clockwise 90°
 * rotate_ccw90: src(1280x800) -> dst(800x1280), counter-clockwise 90°
 */
#include <stdint.h>

/* Clockwise 90°: dst(H-1-y, x) = src(x, y) */
void rotate_cw90(const uint8_t *src, uint8_t *dst,
                 int src_w, int src_h, int src_pitch, int dst_pitch)
{
    int x, y;
    int dst_h = src_w; /* 1280 */
    for (y = 0; y < src_h; y++) {
        const uint32_t *sp = (const uint32_t *)(src + y * src_pitch);
        for (x = 0; x < src_w; x++) {
            int dx = src_h - 1 - y;
            int dy = x;
            uint32_t *dp = (uint32_t *)(dst + dy * dst_pitch + dx * 4);
            *dp = sp[x];
        }
    }
}

/* Counter-clockwise 90°: dst(y, W-1-x) = src(x, y) */
void rotate_ccw90(const uint8_t *src, uint8_t *dst,
                  int src_w, int src_h, int src_pitch, int dst_pitch)
{
    int x, y;
    for (y = 0; y < src_h; y++) {
        const uint32_t *sp = (const uint32_t *)(src + y * src_pitch);
        for (x = 0; x < src_w; x++) {
            int dx = y;
            int dy = src_w - 1 - x;
            uint32_t *dp = (uint32_t *)(dst + dy * dst_pitch + dx * 4);
            *dp = sp[x];
        }
    }
}

/* Block-optimized CW90 */
void rotate_cw90_fast(const uint8_t *src, uint8_t *dst,
                      int src_w, int src_h, int src_pitch, int dst_pitch)
{
    const int BLK = 32;
    int bx, by, x, y;
    for (by = 0; by < src_h; by += BLK) {
        for (bx = 0; bx < src_w; bx += BLK) {
            int ye = by+BLK; if (ye>src_h) ye=src_h;
            int xe = bx+BLK; if (xe>src_w) xe=src_w;
            for (y = by; y < ye; y++) {
                const uint32_t *sp = (const uint32_t *)(src + y * src_pitch);
                int dx_base = src_h - 1 - y;
                for (x = bx; x < xe; x++) {
                    uint32_t *dp = (uint32_t *)(dst + x * dst_pitch + dx_base * 4);
                    *dp = sp[x];
                }
            }
        }
    }
}

/* Block-optimized CCW90 */
void rotate_ccw90_fast(const uint8_t *src, uint8_t *dst,
                       int src_w, int src_h, int src_pitch, int dst_pitch)
{
    const int BLK = 32;
    int bx, by, x, y;
    for (by = 0; by < src_h; by += BLK) {
        for (bx = 0; bx < src_w; bx += BLK) {
            int ye = by+BLK; if (ye>src_h) ye=src_h;
            int xe = bx+BLK; if (xe>src_w) xe=src_w;
            for (y = by; y < ye; y++) {
                const uint32_t *sp = (const uint32_t *)(src + y * src_pitch);
                for (x = bx; x < xe; x++) {
                    int dy = src_w - 1 - x;
                    uint32_t *dp = (uint32_t *)(dst + dy * dst_pitch + y * 4);
                    *dp = sp[x];
                }
            }
        }
    }
}
