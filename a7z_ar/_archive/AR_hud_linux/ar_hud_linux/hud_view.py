"""HUD overlay — port of `HudView.kt` to pygame.

Authored at native 1920x1080 (matches the Radxa A7Z DP-1 output) — no
per-frame software scaling. The Android original used a 800x480 logical
canvas; constants in `theme.py` have been re-pitched so layout proportions
stay the same while text/icons fill the high-resolution display.
"""
from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Optional

import pygame

from .hud_data import HudData, TurnDirection
from . import theme as T


def _load_font(size: int, bold: bool) -> pygame.font.Font:
    # Try a CJK-capable system font first; fall back to pygame's default
    candidates = [
        "Noto Sans CJK SC", "Noto Sans CJK", "WenQuanYi Zen Hei",
        "Source Han Sans CN", "Microsoft YaHei", "SimHei", "PingFang SC",
        "Sarasa Mono SC", "DejaVu Sans",
    ]
    for name in candidates:
        path = pygame.font.match_font(name, bold=bold)
        if path:
            return pygame.font.Font(path, size)
    return pygame.font.SysFont(None, size, bold=bold)


class HudView:
    WIDTH = T.DW
    HEIGHT = T.DH

    def __init__(self, width: int = T.DW, height: int = T.DH) -> None:
        self.WIDTH = width
        self.HEIGHT = height
        self.surface = pygame.Surface((width, height), pygame.SRCALPHA)
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self._anim_t = 0.0
        self._last_frame = time.monotonic()

    # ------------------------------------------------------------------
    # font cache
    # ------------------------------------------------------------------
    def font(self, size: int, bold: bool = False) -> pygame.font.Font:
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = _load_font(size, bold)
        return self._fonts[key]

    # ------------------------------------------------------------------
    # public render — returns the populated SRCALPHA surface
    # ------------------------------------------------------------------
    def render(self, data: HudData, connected: bool = True, status: str = "") -> pygame.Surface:
        now = time.monotonic()
        self._anim_t += now - self._last_frame
        self._last_frame = now

        s = self.surface
        s.fill((0, 0, 0, 0))    # transparent — map shows through

        self._draw_signal_bar(s, left=True, active=data.left_signal)
        self._draw_signal_bar(s, left=False, active=data.right_signal)
        self._draw_time_and_heart(s, data)
        self._draw_speed(s, data)
        self._draw_right_info(s, data)
        self._draw_turn_info(s, data)
        self._draw_status_dot(s, connected, status)
        return s

    # ------------------------------------------------------------------
    # turn-signal side bars
    # ------------------------------------------------------------------
    def _draw_signal_bar(self, surf: pygame.Surface, left: bool, active: bool) -> None:
        glow_w = T.GLOW_WIDTH
        x0 = 0 if left else self.WIDTH - glow_w
        if active:
            pulse = 0.78 + 0.22 * ((math.sin(self._anim_t * 8.2) + 1.0) * 0.5)
        else:
            pulse = 0.26
        edge_a = int(220 * pulse)
        mid_a = int(110 * pulse)
        inner_a = int(25 * pulse)

        bar = pygame.Surface((glow_w, self.HEIGHT), pygame.SRCALPHA)
        # Approximate gradient by drawing vertical bands of varying alpha
        for col in range(glow_w):
            frac = col / glow_w if left else 1.0 - col / glow_w
            if frac < 0.18:
                t = frac / 0.18
                a = edge_a * (1 - t) + mid_a * t
                color = (255, 215, 50, int(a))
            elif frac < 0.45:
                t = (frac - 0.18) / 0.27
                a = mid_a * (1 - t) + inner_a * t
                color = (255, 200, 20, int(a))
            else:
                t = (frac - 0.45) / 0.55
                a = inner_a * (1 - t)
                color = (255, 190, 0, int(a))
            pygame.draw.line(bar, color, (col, 0), (col, self.HEIGHT - 1))
        surf.blit(bar, (x0, 0))

        if active:
            scan_h = self.HEIGHT * T.SCAN_HEIGHT_FRAC
            period = T.SCAN_PERIOD
            progress = (self._anim_t % period) / period
            cy = -scan_h * 0.5 + (self.HEIGHT + scan_h) * progress
            top = max(int(cy - scan_h * 0.5), 0)
            bot = min(int(cy + scan_h * 0.5), self.HEIGHT)
            scan_alpha = int(185 * pulse)
            if bot > top:
                scan = pygame.Surface((glow_w, bot - top), pygame.SRCALPHA)
                for row in range(bot - top):
                    t = row / max(1, bot - top - 1)
                    a = scan_alpha * (1 - abs(0.5 - t) * 2)
                    if a > 0:
                        pygame.draw.line(scan, (255, 245, 190, int(a)), (0, row), (glow_w - 1, row))
                surf.blit(scan, (x0, top))

    # ------------------------------------------------------------------
    # top centre time + top-left heart + speed
    # ------------------------------------------------------------------
    def _draw_time_and_heart(self, surf: pygame.Surface, data: HudData) -> None:
        # Heart icon (animated) — sized for the native canvas
        self._draw_heart(surf, T.HR_ICON_X, T.HR_ICON_Y, 36)
        hr_text = f"{data.heart_rate}" if data.heart_rate > 0 else "---"
        hr_font = self.font(T.FONT_HR_VALUE, bold=True)
        hr_surf = hr_font.render(hr_text, True, T.WHITE)
        surf.blit(hr_surf, (T.HR_TEXT_X, T.HR_TEXT_Y - hr_font.get_ascent() + 4))

        unit_font = self.font(T.FONT_HR_UNIT, bold=False)
        unit_surf = unit_font.render("次/分", True, T.HR_UNIT[:3])
        unit_surf.set_alpha(T.HR_UNIT[3])
        surf.blit(unit_surf, (T.HR_TEXT_X + hr_surf.get_width() + 22,
                              T.HR_TEXT_Y - unit_font.get_ascent() + 18))

        # Time centred
        time_font = self.font(T.FONT_TIME, bold=True)
        t_str = datetime.now().strftime("%H:%M")
        t_surf = time_font.render(t_str, True, T.WHITE)
        surf.blit(t_surf, ((self.WIDTH - t_surf.get_width()) // 2,
                           T.TIME_Y - time_font.get_ascent()))

    def _draw_speed(self, surf: pygame.Surface, data: HudData) -> None:
        spd_font = self.font(T.FONT_SPEED, bold=True)
        spd_text = f"{data.speed} km/h" if data.speed > 0 else "0 km/h"
        spd_surf = spd_font.render(spd_text, True, T.SPEED_GREEN)
        surf.blit(spd_surf, (T.SPEED_X, T.SPEED_Y - spd_font.get_ascent()))

    # ------------------------------------------------------------------
    # heart icon — animated double-layer
    # ------------------------------------------------------------------
    def _draw_heart(self, surf: pygame.Surface, x: int, y: int, size: int) -> None:
        t = (self._anim_t * T.HEART_FREQ) % (2 * math.pi)
        s = math.sin(t)
        beat = 1.0 + 0.14 * s
        alpha = int(200 + 55 * max(0.0, s))

        cx = x + size
        cy = y + int(size * 0.9)
        sz = size * beat

        def heart_poly(scale: float) -> list[tuple[int, int]]:
            pts = []
            steps = 48
            for i in range(steps + 1):
                ang = i / steps * 2 * math.pi
                px = 16 * (math.sin(ang) ** 3)
                py = -(13 * math.cos(ang) - 5 * math.cos(2 * ang)
                       - 2 * math.cos(3 * ang) - math.cos(4 * ang))
                pts.append((int(cx + px * scale / 16), int(cy + py * scale / 16)))
            return pts

        outer = heart_poly(sz)
        pygame.draw.polygon(surf, (*T.HEART_RED_OUTLINE, min(alpha, 200)), outer, width=6)
        pygame.draw.polygon(surf, (*T.HEART_RED_BOTTOM, alpha), outer)
        smaller = heart_poly(sz * 0.7)
        pygame.draw.polygon(surf, (*T.HEART_RED_TOP, max(0, alpha - 60)), smaller)
        pygame.draw.circle(surf, (255, 255, 255, int(alpha * 0.55)),
                           (int(cx - sz * 0.22), int(cy - sz * 0.28)),
                           max(1, int(sz * 0.1)))

    # ------------------------------------------------------------------
    # right-side navigation info blocks
    # ------------------------------------------------------------------
    def _draw_right_info(self, surf: pygame.Surface, data: HudData) -> None:
        blocks = [
            ("目的地", data.destination),
            ("剩余时间", data.remaining_time),
            ("剩余距离", data.remaining_distance),
            ("当前位置", data.current_location),
        ]
        x = T.RIGHT_BLOCK_X
        y = T.RIGHT_BLOCK_Y
        for label, value in blocks:
            self._draw_info_block(surf, x, y, label, value)
            y += T.BLOCK_GAP

    def _draw_info_block(self, surf: pygame.Surface, x: int, y: int, label: str, value: str) -> None:
        lf = self.font(T.FONT_LABEL, bold=False)
        vf = self.font(T.FONT_VALUE, bold=True)
        ls = lf.render(label, True, T.LABEL_GREY)
        vs = vf.render(value, True, T.WHITE)
        surf.blit(ls, (x, y))
        surf.blit(vs, (x, y + 70))

    # ------------------------------------------------------------------
    # turn distance text (left middle)
    # ------------------------------------------------------------------
    def _draw_turn_info(self, surf: pygame.Surface, data: HudData) -> None:
        label = data.next_turn_direction.label
        if not label:
            return
        dir_font = self.font(T.FONT_TURN_DIR, bold=False)
        dist_font = self.font(T.FONT_TURN_DIST, bold=True)
        ds = dir_font.render(label, True, T.TURN_CYAN)
        vs = dist_font.render(data.next_turn_distance, True, T.WHITE)
        surf.blit(ds, (T.TURN_X, T.TURN_Y - dir_font.get_ascent()))
        surf.blit(vs, (T.TURN_X, T.TURN_Y + 100 - dist_font.get_ascent()))

    # ------------------------------------------------------------------
    # tiny status dot in lower-left
    # ------------------------------------------------------------------
    def _draw_status_dot(self, surf: pygame.Surface, connected: bool, status: str) -> None:
        color = (0, 255, 120) if connected else (255, 80, 80)
        pygame.draw.circle(surf, color, (32, self.HEIGHT - 32), 10)
        if status:
            f = self.font(T.FONT_STATUS, bold=False)
            txt = f.render(status, True, (220, 220, 220))
            txt.set_alpha(180)
            surf.blit(txt, (56, self.HEIGHT - 32 - f.get_ascent() // 2))
