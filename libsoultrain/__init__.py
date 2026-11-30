"""soultrain: a groovy train rolls across your terminal.

It starts far away on the right, grows as it gets closer, then rolls across
the screen and off to the left, with SOUL TRAIN lit up over it. When it is
gone the screen is put back the way it was.

The train is drawn from simple shapes (a body, curls, clouds...) at whatever
size it needs to be, so it can grow smoothly from a speck to full size.
"""

import curses
import math
import sys
import time

FPS = 30
ASPECT = 0.5  # a terminal cell is about twice as tall as it is wide

APPROACH_SECS = 3.6
CROSS_SECS = 3.0
HOLD_SECS = 1.0
FAR = 14.0  # how far away the train starts (it is 1/FAR of full size)

# The train in world units: u runs from the nose (0) to the tail (1), v runs
# down. Everything sits between these:
TOP_V, BOTTOM_V = 0.01, 0.52
LEFT_U, RIGHT_U = -0.01, 1.13

# ---------------------------------------------------------------- colors

COLORS_256 = {
    "magenta": 201, "pink": 205, "yellow": 226, "orange": 208, "red": 196,
    "gold": 220, "ribbon": 160, "body": 146, "bodylight": 189, "bodydark": 60,
    "steel": 243, "lamp": 229, "cow": 103, "wheel": 124, "smoke": 255,
    "smokedim": 250, "neon": 48, "neonhi": 158,
}
COLORS_8 = {
    "magenta": curses.COLOR_MAGENTA, "pink": curses.COLOR_MAGENTA,
    "yellow": curses.COLOR_YELLOW, "orange": curses.COLOR_YELLOW,
    "red": curses.COLOR_RED, "gold": curses.COLOR_YELLOW,
    "ribbon": curses.COLOR_RED, "body": curses.COLOR_BLUE,
    "bodylight": curses.COLOR_WHITE, "bodydark": curses.COLOR_BLUE,
    "steel": curses.COLOR_WHITE, "lamp": curses.COLOR_YELLOW,
    "cow": curses.COLOR_BLUE, "wheel": curses.COLOR_RED,
    "smoke": curses.COLOR_WHITE, "smokedim": curses.COLOR_WHITE,
    "neon": curses.COLOR_GREEN, "neonhi": curses.COLOR_WHITE,
}
PAIR = {}  # color name -> curses attribute


def init_colors():
    if not curses.has_colors():
        for name in COLORS_256:
            PAIR[name] = curses.A_NORMAL
        return
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK
    table = COLORS_256 if curses.COLORS >= 256 else COLORS_8
    for i, (name, fg) in enumerate(table.items(), start=1):
        curses.init_pair(i, fg, bg)
        attr = curses.color_pair(i)
        if table is COLORS_8 and name in ("yellow", "magenta", "neonhi", "smoke", "lamp"):
            attr |= curses.A_BOLD
        PAIR[name] = attr


# ---------------------------------------------------------------- drawing


class Canvas:
    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.ch = [[" "] * cols for _ in range(rows)]
        self.co = [[None] * cols for _ in range(rows)]

    def put(self, r, c, ch, color):
        if 0 <= r < self.rows and 0 <= c < self.cols:
            self.ch[r][c] = ch
            self.co[r][c] = color

    def show(self, scr):
        scr.erase()
        for r in range(self.rows):
            row_ch, row_co = self.ch[r], self.co[r]
            c = 0
            while c < self.cols:
                color = row_co[c]
                start = c
                while c < self.cols and row_co[c] == color:
                    c += 1
                if color is None:
                    continue
                text = "".join(row_ch[start:c])
                if r == self.rows - 1 and c == self.cols:
                    text = text[:-1]  # curses can't write the bottom-right cell
                try:
                    scr.addstr(r, start, text, PAIR[color])
                except curses.error:
                    pass
        scr.refresh()


class View:
    """Maps world units to cells: S columns per world unit, origin at (ox, oy)."""

    def __init__(self, s, ox, oy):
        self.s, self.ox, self.oy = s, ox, oy

    def cell(self, u, v):
        return self.oy + v * self.s * ASPECT, self.ox + u * self.s

    def world(self, r, c):
        return (c + 0.5 - self.ox) / self.s, (r + 0.5 - self.oy) / (self.s * ASPECT)


def edge_char(up, down, left, right):
    if up and down and left and right:
        return None
    if not up and not left:
        return "/"
    if not up and not right:
        return "\\"
    if not down and not left:
        return "\\"
    if not down and not right:
        return "/"
    if not up:
        return "-"
    if not down:
        return "_"
    return "(" if not left else ")"


def fill(cv, view, box, inside, texture):
    """Paint every cell whose center is inside the shape.

    texture(u, v, edge) returns (char, color); edge is the outline char for
    cells on the border, or None inside.
    """
    u0, v0, u1, v1 = box
    r0, c0 = view.cell(u0, v0)
    r1, c1 = view.cell(u1, v1)
    du, dv = 1.0 / view.s, 1.0 / (view.s * ASPECT)
    for r in range(max(0, int(r0) - 1), min(cv.rows, int(r1) + 2)):
        for c in range(max(0, int(c0) - 1), min(cv.cols, int(c1) + 2)):
            u, v = view.world(r, c)
            if not inside(u, v):
                continue
            edge = edge_char(inside(u, v - dv), inside(u, v + dv),
                             inside(u - du, v), inside(u + du, v))
            ch, color = texture(u, v, edge)
            cv.put(r, c, ch, color)


def line_char(dc, dr, frac):
    """The char that best follows a line going dc columns and dr rows.

    frac is where the line crosses the cell, top (0) to bottom (1), which
    picks - or _ for shallow lines so they step smoothly.
    """
    ang = math.degrees(math.atan2(-dr / ASPECT, dc)) % 180
    if ang < 25 or ang >= 155:
        return "-" if frac < 0.6 else "_"
    if ang < 65:
        return "/"
    if ang < 115:
        return "|"
    return "\\"


def stroke(cv, view, pts, color, width):
    """Draw a curve (world points) as a line of -, _, /, \\ and | chars."""
    cells = [view.cell(u, v) for u, v in pts]
    w = max(1, int(round(width * view.s)))  # line width in columns
    done = set()
    for (r0, c0), (r1, c1) in zip(cells, cells[1:]):
        dc, dr = c1 - c0, r1 - r0
        vis = math.hypot(dc, dr / ASPECT)
        if vis < 1e-9:
            continue
        steps = max(1, int(vis * 3))
        for i in range(steps + 1):
            t = i / steps
            r, c = r0 + dr * t, c0 + dc * t
            ch = line_char(dc, dr, r - math.floor(r))
            for k in range(w):
                # thicken across the line: down for flat lines, sideways otherwise
                if ch in "-_":
                    cell = (int(r) + k, int(c))
                else:
                    cell = (int(r), int(c) + k)
                if cell not in done:
                    done.add(cell)
                    cv.put(cell[0], cell[1], ch, color)


def bezier(p0, p1, p2, p3, n):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


# ---------------------------------------------------------------- the train

# Streamers flowing back from the front: (color, start, pull, curl center,
# curl radius, entry angle, turn direction).
SWIRLS = [
    ("magenta", (0.16, 0.29), (0.14, 0.13), (0.30, 0.105), 0.065, math.pi / 2, -1),
    ("yellow", (0.22, 0.29), (0.30, 0.17), (0.52, 0.090), 0.075, math.pi / 2, -1),
    ("pink", (0.28, 0.29), (0.46, 0.23), (0.74, 0.115), 0.070, math.pi / 2, -1),
    ("orange", (0.34, 0.29), (0.62, 0.27), (0.93, 0.180), 0.060, -math.pi / 2, 1),
]

CLOUDS = [(0.31, 0.470, 0.040), (0.38, 0.478, 0.046), (0.46, 0.466, 0.050),
          (0.54, 0.478, 0.046), (0.61, 0.462, 0.052), (0.69, 0.476, 0.046),
          (0.77, 0.465, 0.050), (0.85, 0.472, 0.046), (0.93, 0.462, 0.050),
          (1.01, 0.472, 0.042), (1.08, 0.468, 0.034)]

WHEELS = [0.27, 0.38, 0.49, 0.60, 0.71]


def swirl_points(spec, t):
    _, p0, p1, center, rad, a0, turn = spec
    sway = 0.012 * math.sin(2.2 * t + center[0] * 9)
    cx, cy = center[0], center[1] + sway
    tx, ty = turn * -math.sin(a0), turn * math.cos(a0)  # tangent entering the curl
    entry = (cx + rad * math.cos(a0), cy + rad * math.sin(a0))
    p2 = (entry[0] - tx * 0.12, entry[1] - ty * 0.12)
    pts = bezier(p0, (p1[0], p1[1] + sway / 2), p2, entry, 40)
    n = 50
    for i in range(1, n + 1):
        f = i / n
        a = a0 + turn * f * 1.7 * math.pi
        r = rad * (1 - 0.65 * f)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def draw_train(cv, view, t, frame):
    s = view.s

    # ribbon: a broad dark red flag streaming back from the front
    def rib_edges(u):
        k = (u - 0.16) / 0.68
        wave = 0.010 * math.sin(11 * u - 5 * t)
        top = 0.29 - 0.17 * math.sin(math.pi * min(1, k) * 0.8) + wave
        return top, top + 0.075 * (1 - 0.55 * k) + wave * 0.5

    def rib_in(u, v):
        if not 0.16 <= u <= 0.84:
            return False
        top, bot = rib_edges(u)
        return top <= v <= bot

    fill(cv, view, (0.15, 0.10, 0.85, 0.30), rib_in,
         lambda u, v, e: (":", "ribbon"))

    # neon streamers
    for spec in SWIRLS:
        stroke(cv, view, swirl_points(spec, t), spec[0], 0.009)

    # smokestack
    def stack_in(u, v):
        return 0.158 <= u <= 0.198 and 0.238 <= v <= 0.30

    fill(cv, view, (0.15, 0.23, 0.2, 0.3), stack_in,
         lambda u, v, e: ((e if e in "()" else "=") if e else "|", "steel"))

    # body: a long streamlined boiler
    def body_in(u, v):
        x, y = (u - 0.5) / 0.38, (v - 0.36) / 0.075
        return abs(x) ** 5 + y * y <= 1

    def body_tex(u, v, e):
        if e:
            return e, "bodydark"
        y = (v - 0.36) / 0.075
        if abs((u - 0.2) * 10 - round((u - 0.2) * 10)) * 0.1 < 0.5 / s and u > 0.2:
            return "|", "bodydark"
        if y < -0.45:
            return "=", "bodylight"
        if y > 0.5:
            return "=", "bodydark"
        if abs(y + 0.05) < 0.5 / (s * ASPECT * 0.075) + 0.12:
            return ("o", "lamp") if (u * 16) % 1 < 0.5 else ("#", "body")
        return "#", "body"

    fill(cv, view, (0.11, 0.28, 0.89, 0.44), body_in, body_tex)

    # nose and headlight
    def nose_in(u, v):
        return ((u - 0.135) / 0.05) ** 2 + ((v - 0.36) / 0.082) ** 2 <= 1

    fill(cv, view, (0.08, 0.27, 0.19, 0.45), nose_in,
         lambda u, v, e: (e or "8", "steel"))
    r, c = view.cell(0.092, 0.335)
    cv.put(int(r), int(c), "@", "lamp")

    # wheels (behind the clouds), spinning
    spin = "|/-\\"[frame % 4]
    for wu in WHEELS:
        def wheel_in(u, v, wu=wu):
            return (u - wu) ** 2 + (v - 0.445) ** 2 <= 0.03 ** 2

        fill(cv, view, (wu - 0.04, 0.4, wu + 0.04, 0.49), wheel_in,
             lambda u, v, e: (e or " ", "wheel"))
        r, c = view.cell(wu, 0.445)
        cv.put(int(r), int(c), spin, "wheel")

    # cowcatcher: a ribbed fan at the front
    cx, cy = 0.075, 0.47

    def cow_in(u, v):
        return v <= cy and ((u - cx) / 0.075) ** 2 + ((v - cy) / 0.085) ** 2 <= 1

    def cow_tex(u, v, e):
        if e:
            return e, "cow"
        ang = math.atan2(cy - v, u - cx)
        if (ang / math.pi * 9) % 1 < 0.4:
            return ("/" if ang < math.pi * 0.4 else "\\" if ang > math.pi * 0.6 else "|"), "cow"
        return " ", "cow"

    fill(cv, view, (0.0, 0.38, 0.15, 0.48), cow_in, cow_tex)

    # clouds of steam along the bottom, billowing
    for i, (cu, cv_, cr) in enumerate(CLOUDS):
        cu += 0.008 * math.sin(2.3 * t + i)
        cr *= 1 + 0.12 * math.sin(3.1 * t + i * 1.7)

        def cloud_in(u, v, cu=cu, cv_=cv_, cr=cr):
            return (u - cu) ** 2 + (v - cv_) ** 2 <= cr * cr

        def cloud_tex(u, v, e, cv_=cv_, cr=cr):
            if e:
                return e, "smoke"
            return ("." if v > cv_ + cr * 0.45 else " "), "smokedim"

        fill(cv, view, (cu - cr, cv_ - cr, cu + cr, cv_ + cr), cloud_in, cloud_tex)


def draw_puffs(cv, puffs, now):
    """Steam left behind on the track (cell coordinates), shrinking away."""
    view = View(1.0, 0.0, 0.0)  # world units = columns, v doubled
    for born, col, row, rad in puffs:
        age = now - born
        r = rad * (1 - age / 1.4)
        if r <= 0.6:
            continue
        cu, cvv = col, row / ASPECT

        def inside(u, v, cu=cu, cvv=cvv, r=r):
            return (u - cu) ** 2 + (v - cvv) ** 2 <= r * r

        fill(cv, view, (cu - r, cvv - r, cu + r, cvv + r), inside,
             lambda u, v, e: (e or " ", "smokedim"))


# ---------------------------------------------------------------- the sign

FONT = {
    "S": [" ##### ",
          "##     ",
          " ##### ",
          "     ##",
          " ##### "],
    "O": [" ##### ",
          "##   ##",
          "##   ##",
          "##   ##",
          " ##### "],
    "U": ["##   ##",
          "##   ##",
          "##   ##",
          "##   ##",
          " ##### "],
    "L": ["##     ",
          "##     ",
          "##     ",
          "##     ",
          "#######"],
    "T": ["########",
          "   ##   ",
          "   ##   ",
          "   ##   ",
          "   ##   "],
    "R": ["###### ",
          "##   ##",
          "###### ",
          "##  ## ",
          "##   ##"],
    "A": [" ##### ",
          "##   ##",
          "#######",
          "##   ##",
          "##   ##"],
    "I": ["######",
          "  ##  ",
          "  ##  ",
          "  ##  ",
          "######"],
    "N": ["##   ##",
          "###  ##",
          "## # ##",
          "##  ###",
          "##   ##"],
    " ": ["   "] * 5,
}


def sign_lines(text):
    rows = len(FONT["S"])
    out = [""] * rows
    for ch in text:
        glyph = FONT[ch]
        w = max(len(g) for g in glyph)
        for i in range(rows):
            out[i] += glyph[i].ljust(w) + " "
    return [line.rstrip() for line in out]


SIGN = sign_lines("SOUL TRAIN")
SIGN_SMALL = ["S O U L   T R A I N"]


def draw_sign(cv, top, lines, lit, now, frame):
    """lit: how many columns of the sign are switched on, left to right."""
    width = max(len(line) for line in lines)
    left = (cv.cols - width) // 2
    sweep = (now * 40) % (width + 30) - 15  # a bright band running across
    for i, line in enumerate(lines):
        for j, ch in enumerate(line):
            if ch == " " or j >= lit:
                continue
            # a just-lit letter flickers a little
            if lit - j < 6 and (frame * 7 + j * 13) % 5 == 0:
                continue
            color = "neonhi" if abs(j - sweep) < 4 else "neon"
            cv.put(top + i, left + j, ch, color)


# ---------------------------------------------------------------- show time


def ease_in(x):
    return x * x


def run(scr):
    curses.curs_set(0)
    scr.nodelay(True)
    init_colors()
    rows, cols = scr.getmaxyx()

    if cols >= 2 * len(SIGN[0]) + 4 and rows >= 50:
        lines = [''.join(ch * 2 for ch in line) for line in SIGN for _ in (0, 1)]
    elif cols >= len(SIGN[0]) + 2 and rows >= 16:
        lines = SIGN
    else:
        lines = SIGN_SMALL
    sign_h = len(lines)
    width_w = RIGHT_U - LEFT_U
    height_w = BOTTOM_V - TOP_V

    # full size: as big as fits under the sign
    s_full = min(cols * 0.72, (rows - sign_h - 3) / (height_w * ASPECT), 140)
    s_full = max(s_full, 12)
    train_top = sign_h + 2
    oy_full = train_top - TOP_V * s_full * ASPECT
    ground_full = oy_full + BOTTOM_V * s_full * ASPECT
    ox_full = cols - RIGHT_U * s_full - 1

    horizon = rows * 0.42
    vanish = cols * 0.86

    def approach_view(p):
        z = 1 / (1 / FAR + (1 - 1 / FAR) * ease_in(p))
        s = s_full / z
        ground = horizon + (ground_full - horizon) / z
        ox = vanish + (ox_full - vanish) / z
        return View(s, ox, ground - BOTTOM_V * s * ASPECT)

    # cross at the speed the approach ended with, speeding up
    v0 = (approach_view(1.0).ox - approach_view(0.98).ox) / (0.02 * APPROACH_SECS)
    v0 = min(v0, 0)
    dist = (ox_full - (-RIGHT_U * s_full - 2))
    accel = max(0.0, 2 * (dist + v0 * CROSS_SECS) / CROSS_SECS ** 2)

    puffs = []
    start = time.monotonic()
    frame = 0
    total = APPROACH_SECS + CROSS_SECS + HOLD_SECS
    while True:
        now = time.monotonic() - start
        if now >= total:
            break
        key = scr.getch()
        if key in (ord("q"), 27):
            break

        cv = Canvas(rows, cols)
        if now < APPROACH_SECS:
            view = approach_view(now / APPROACH_SECS)
        elif now < APPROACH_SECS + CROSS_SECS:
            t = now - APPROACH_SECS
            ox = ox_full + v0 * t - 0.5 * accel * t * t
            view = View(s_full, ox, oy_full)
            if frame % 3 == 0:  # leave a little steam behind
                r, c = view.cell(1.05, 0.47)
                puffs.append((now, c, r, s_full * 0.035))
        else:
            view = None

        draw_puffs(cv, puffs, now)
        if view is not None:
            draw_train(cv, view, now, frame)
        if now >= APPROACH_SECS:
            lit = int((now - APPROACH_SECS) * 90 * len(lines[0]) / len(SIGN[0]))
            draw_sign(cv, 1, lines, lit, now, frame)
        cv.show(scr)

        frame += 1
        delay = start + frame / FPS - time.monotonic()
        if delay > 0:
            time.sleep(delay)


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print("usage: soultrain\n\nTake a ride on the SOUL TRAIN. Press q to get off early.")
        return
    if not sys.stdout.isatty():
        print("SOUL TRAIN!")
        return
    try:
        curses.wrapper(run)
    except KeyboardInterrupt:
        pass
    except curses.error:
        print("SOUL TRAIN! (the terminal is too small for the train)")
