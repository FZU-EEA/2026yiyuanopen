"""Colors + layout constants. Native 1920x1080 — no per-frame upscaling."""

# Canvas dimensions — HUD is authored at native screen size
DW = 1920
DH = 1080

# Colors (R, G, B[, A])
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
HR_UNIT = (230, 230, 230, 210)
SPEED_GREEN = (0, 255, 136)
TURN_CYAN = (0, 204, 255)
LABEL_GREY = (136, 136, 136)
HEART_RED_OUTLINE = (255, 60, 80)
HEART_RED_TOP = (255, 100, 120)
HEART_RED_BOTTOM = (200, 20, 50)

# Turn signal bar gradient anchors (yellow)
SIG_BRIGHT = (255, 220, 80)
SIG_MID = (255, 205, 25)
SIG_DIM = (255, 190, 0)
SIG_SCAN_HI = (255, 245, 190)

# Glow bar widths/animation (native px)
GLOW_WIDTH = 280       # ~120 × 2.4
SCAN_HEIGHT_FRAC = 0.30
SCAN_PERIOD = 1.3      # seconds
HEART_FREQ = 4.0       # bpm-ish for icon animation

# Font sizes (native px)
FONT_TIME = 96         # was 44 → scaled up + rounded
FONT_HR_VALUE = 116
FONT_HR_UNIT = 60
FONT_SPEED = 76
FONT_LABEL = 48
FONT_VALUE = 72
FONT_TURN_DIST = 80
FONT_TURN_DIR = 56
FONT_STATUS = 28

# HUD layout (native 1920x1080)
HR_ICON_X = 100
HR_ICON_Y = 90
HR_TEXT_X = 200
HR_TEXT_Y = 150
TIME_Y = 140
SPEED_X = 100
SPEED_Y = 310
TURN_X = 100
TURN_Y = 470
RIGHT_BLOCK_X = DW - 560
RIGHT_BLOCK_Y = 85
BLOCK_GAP = 198        # ~88 × 2.25
