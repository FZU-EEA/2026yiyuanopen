#!/usr/bin/env python3
"""Touch drawing app using C-based fast I2C reader via FIFO.
Supports multi-touch, high sample rate."""

import os, time, subprocess, signal, select

os.environ["SDL_VIDEODRIVER"] = "KMSDRM"
os.environ["SDL_KMSDRM_DEVICE"] = "/dev/dri/card0"

import pygame

WIDTH, HEIGHT = 800, 1280
FIFO_PATH = "/tmp/touch.fifo"
BRUSH_SIZE = 6
TOOLBAR_H = 80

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

def draw_toolbar(screen, sel):
    pygame.draw.rect(screen, GRAY, (0, 0, WIDTH, TOOLBAR_H))
    bw = WIDTH // (len(COLORS) + 1)
    for i, c in enumerate(COLORS):
        x = i * bw + 5
        pygame.draw.rect(screen, c, (x, 8, bw - 10, TOOLBAR_H - 16))
        if i == sel:
            pygame.draw.rect(screen, WHITE, (x - 2, 6, bw - 6, TOOLBAR_H - 12), 2)
    cx = len(COLORS) * bw + 5
    pygame.draw.rect(screen, BLACK, (cx, 8, bw - 10, TOOLBAR_H - 16))
    font = pygame.font.Font(None, 36)
    screen.blit(font.render("CLR", True, WHITE), (cx + 10, 25))
    pygame.draw.line(screen, WHITE, (0, TOOLBAR_H - 1), (WIDTH, TOOLBAR_H - 1), 2)

def main():
    print("Touch Draw (Fast C reader) starting...", flush=True)

    # Start C reader
    c_proc = subprocess.Popen(["/usr/local/bin/gt911-fast", FIFO_PATH],
                               stderr=subprocess.PIPE)
    time.sleep(0.5)

    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.FULLSCREEN)

    # Open FIFO for reading (non-blocking)
    fifo_fd = os.open(FIFO_PATH, os.O_RDONLY | os.O_NONBLOCK)
    fifo_file = os.fdopen(fifo_fd, 'r')

    current_color_idx = 0
    current_color = COLORS[0]
    bw = WIDTH // (len(COLORS) + 1)

    screen.fill(BLACK)
    draw_toolbar(screen, current_color_idx)
    pygame.display.flip()

    prev = {}  # track_id -> (x, y)
    drawing = False
    toolbar_mode = False
    running = True

    print("Ready! Touch to draw. (60 sec)", flush=True)
    start = time.time()
    buf = ""

    while running and (time.time() - start) < 60:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                running = False

        # Read all available lines from FIFO
        need_flip = False
        try:
            chunk = os.read(fifo_fd, 4096).decode('ascii', errors='ignore')
            buf += chunk
        except (BlockingIOError, OSError):
            pass

        while '\n' in buf:
            line, buf = buf.split('\n', 1)
            parts = line.strip().split()
            if not parts:
                continue

            count = int(parts[0])
            if count == 0:
                prev = {}
                drawing = False
                toolbar_mode = False
                continue

            points = []
            for i in range(count):
                if 1 + i*2 + 1 < len(parts):
                    x = int(parts[1 + i*2])
                    y = int(parts[2 + i*2])
                    points.append((x, y))

            if not points:
                continue

            x, y = points[0]

            if drawing:
                if y < TOOLBAR_H:
                    pass  # Ignore toolbar jumps while drawing
                elif 0 in prev:
                    px, py = prev[0]
                    if abs(x - px) + abs(y - py) < 120:
                        pygame.draw.circle(screen, current_color, (x, y), BRUSH_SIZE)
                        dx, dy = x - px, y - py
                        d = max(abs(dx), abs(dy))
                        if d > 0:
                            for t in range(0, d, max(1, BRUSH_SIZE // 3)):
                                ix = px + dx * t // d
                                iy = py + dy * t // d
                                pygame.draw.circle(screen, current_color, (ix, iy), BRUSH_SIZE)
                        need_flip = True
                        prev[0] = (x, y)
                    # else: jump too big, skip
                else:
                    pygame.draw.circle(screen, current_color, (x, y), BRUSH_SIZE)
                    need_flip = True
                    prev[0] = (x, y)

                # Draw additional touch points (multi-touch)
                for i, (mx, my) in enumerate(points[1:], 1):
                    if my >= TOOLBAR_H:
                        pygame.draw.circle(screen, current_color, (mx, my), BRUSH_SIZE)
                        if i in prev:
                            pmx, pmy = prev[i]
                            if abs(mx - pmx) + abs(my - pmy) < 120:
                                dx, dy = mx - pmx, my - pmy
                                d = max(abs(dx), abs(dy))
                                if d > 0:
                                    for t in range(0, d, max(1, BRUSH_SIZE // 3)):
                                        pygame.draw.circle(screen, current_color,
                                            (pmx + dx*t//d, pmy + dy*t//d), BRUSH_SIZE)
                        need_flip = True
                        prev[i] = (mx, my)

            elif toolbar_mode:
                pass
            else:
                # New touch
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
                    need_flip = True
                else:
                    drawing = True
                    pygame.draw.circle(screen, current_color, (x, y), BRUSH_SIZE)
                    prev[0] = (x, y)
                    need_flip = True

        if need_flip:
            pygame.display.flip()

        time.sleep(0.003)

    # Cleanup
    c_proc.send_signal(signal.SIGTERM)
    c_proc.wait(timeout=3)
    pygame.quit()
    print("Exit.", flush=True)

if __name__ == "__main__":
    main()
