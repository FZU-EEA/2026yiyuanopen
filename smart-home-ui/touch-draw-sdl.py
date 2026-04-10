#!/usr/bin/env python3
"""Touch + Display test using pygame with DRM/KMS backend.
Safe, no mmap fb0 deadlock."""

import os, struct, fcntl, time

# Force SDL to use DRM/KMS
os.environ["SDL_VIDEODRIVER"] = "KMSDRM"
os.environ["SDL_KMSDRM_DEVICE"] = "/dev/dri/card0"

import pygame

# ── Screen ──
WIDTH, HEIGHT = 800, 1280

# ── I2C (GT911) ──
I2C_BUS = 4
I2C_ADDR = 0x14
I2C_SLAVE_FORCE = 0x0706

# ── Colors ──
BLACK   = (0, 0, 0)
WHITE   = (255, 255, 255)
RED     = (255, 0, 0)
GREEN   = (0, 255, 0)
BLUE    = (0, 0, 255)
YELLOW  = (255, 255, 0)
CYAN    = (0, 255, 255)
MAGENTA = (255, 0, 255)
ORANGE  = (255, 136, 0)
GRAY    = (80, 80, 80)

COLORS = [RED, GREEN, BLUE, YELLOW, CYAN, MAGENTA, ORANGE, WHITE]
TOOLBAR_H = 80
BRUSH_SIZE = 6


class TouchReader:
    def __init__(self):
        self.fd = os.open(f"/dev/i2c-{I2C_BUS}", os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE_FORCE, I2C_ADDR)
        self._w16(0x814E, b"\x00")

    def _r16(self, reg, n):
        os.write(self.fd, struct.pack(">H", reg))
        return os.read(self.fd, n)

    def _w16(self, reg, data):
        os.write(self.fd, struct.pack(">H", reg) + data)

    def read(self):
        try:
            # Read status + first touch point in one shot (5 bytes: 1 status + 4 coords)
            data = self._r16(0x814E, 7)
            s = data[0]
            if not (s & 0x80):
                return []
            count = s & 0x0F
            if count == 0 or count > 10:
                self._w16(0x814E, b"\x00")
                return []
            # Only use first touch point (bytes 2-5, skip byte 1 which is track id)
            raw_x = data[2] | (data[3] << 8)
            raw_y = data[4] | (data[5] << 8)
            self._w16(0x814E, b"\x00")
            if raw_x > 1300 or raw_y > 900:
                return []  # Out of range = noise
            # GT911 landscape -> screen portrait: swap + mirror X
            return [(800 - raw_y, raw_x)]
        except OSError:
            return []

    def close(self):
        os.close(self.fd)


def draw_toolbar(screen, selected):
    pygame.draw.rect(screen, GRAY, (0, 0, WIDTH, TOOLBAR_H))
    bw = WIDTH // (len(COLORS) + 1)
    for i, c in enumerate(COLORS):
        x = i * bw + 5
        pygame.draw.rect(screen, c, (x, 8, bw - 10, TOOLBAR_H - 16))
        if i == selected:
            pygame.draw.rect(screen, WHITE, (x - 2, 6, bw - 6, TOOLBAR_H - 12), 2)
    # CLR button
    cx = len(COLORS) * bw + 5
    pygame.draw.rect(screen, BLACK, (cx, 8, bw - 10, TOOLBAR_H - 16))
    font = pygame.font.Font(None, 36)
    txt = font.render("CLR", True, WHITE)
    screen.blit(txt, (cx + 10, 25))
    pygame.draw.line(screen, WHITE, (0, TOOLBAR_H - 1), (WIDTH, TOOLBAR_H - 1), 2)


def main():
    print("Touch Draw (SDL2/KMSDRM) starting...", flush=True)

    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.FULLSCREEN)
    pygame.display.set_caption("Touch Draw")
    print(f"Display: {screen.get_size()}", flush=True)

    touch = TouchReader()

    current_color_idx = 0
    current_color = COLORS[0]
    bw = WIDTH // (len(COLORS) + 1)

    screen.fill(BLACK)
    draw_toolbar(screen, current_color_idx)
    pygame.display.flip()

    prev = None
    drawing = False
    toolbar_mode = False
    running = True
    print("Ready! Touch to draw. (60 sec timeout)", flush=True)

    start = time.time()
    while running and (time.time() - start) < 60:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False

        points = touch.read()
        if points:
            x, y = points[0]

            if drawing:
                # Currently drawing on canvas
                if y < TOOLBAR_H:
                    # Finger jumped to toolbar = noise on lift, ignore
                    pass
                elif prev and (abs(x - prev[0]) + abs(y - prev[1])) > 120:
                    # Big jump = noise, skip but don't break drawing
                    pass
                else:
                    pygame.draw.circle(screen, current_color, (x, y), BRUSH_SIZE)
                    if prev:
                        px, py = prev
                        dx, dy = x - px, y - py
                        d = max(abs(dx), abs(dy))
                        if 0 < d:
                            for t in range(0, d, max(1, BRUSH_SIZE // 4)):
                                ix = px + dx * t // d
                                iy = py + dy * t // d
                                pygame.draw.circle(screen, current_color, (ix, iy), BRUSH_SIZE)
                    pygame.display.flip()
                    prev = (x, y)
            elif toolbar_mode:
                # Touching toolbar area
                pass  # Already handled on first touch
            else:
                # New touch - decide mode
                if y < TOOLBAR_H:
                    toolbar_mode = True
                    idx = x // bw
                    if idx < len(COLORS):
                        current_color_idx = idx
                        current_color = COLORS[idx]
                        draw_toolbar(screen, current_color_idx)
                    elif idx == len(COLORS):
                        screen.fill(BLACK)
                        draw_toolbar(screen, current_color_idx)
                    pygame.display.flip()
                else:
                    drawing = True
                    pygame.draw.circle(screen, current_color, (x, y), BRUSH_SIZE)
                    pygame.display.flip()
                    prev = (x, y)
        else:
            # Finger lifted - reset state
            prev = None
            drawing = False
            toolbar_mode = False

        time.sleep(0.005)

    touch.close()
    pygame.quit()
    print("Exit.", flush=True)


if __name__ == "__main__":
    main()
