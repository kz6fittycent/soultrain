"""A cartoon streamliner on a curving track, in 3D, drawn with Pillow.

The train starts far away, heading toward the viewer at an angle, follows the
curve and runs broadside across the screen and off to the left. Each keyframe
is drawn exactly as the camera sees it: flat cartoon shading, a thick outline,
glowing neon swirls streaming over the top and steam clouds along the bottom.

World units are meters. X is right, Y is up, Z is away from the camera.
On the train, x runs back from the nose, y up from the rail, z to its right.
"""

import math

from PIL import Image, ImageDraw, ImageFilter

from . import bezier

SS = 2  # draw at twice the size and shrink, for smooth edges
INK = (28, 14, 38, 255)

# ---------------------------------------------------------------- the train

L = 18.0  # length
AXIS_Y, HALF_W, HALF_H = 2.15, 1.45, 1.55
SKIRT_Y = 0.6  # the body's skirt comes down to here
NOSE, TAIL = 3.4, 1.3
ROUND = 2.6  # cross-section: 2 = ellipse, higher = boxier

COL = {
    "body": (165, 150, 205), "roof": (120, 105, 170), "skirt": (95, 70, 140),
    "stripe": (245, 195, 70), "stripe2": (255, 90, 170), "steel": (125, 128, 150),
    "steello": (78, 80, 98), "lamp": (255, 240, 160), "wheel": (60, 45, 70),
    "smoke": (250, 250, 255), "smokelo": (205, 210, 230), "ribbon": (165, 25, 45),
    "ribbonhi": (215, 70, 85), "rail": (175, 180, 200), "tie": (120, 80, 60),
    "magenta": (255, 60, 200), "yellow": (255, 225, 60), "pink": (255, 110, 170),
    "orange": (255, 150, 40),
}
LIGHT = (-0.35, 0.85, -0.4)


def _norm(v):
    m = math.sqrt(sum(a * a for a in v)) or 1.0
    return tuple(a / m for a in v)


LIGHT = _norm(LIGHT)


def _scale(x):
    """How fat the body is at x (1 in the middle, rounding off at both ends)."""
    if x < NOSE:
        k = (NOSE - x) / NOSE
        return math.sqrt(max(0.0, 1 - k * k))
    if x > L - TAIL:
        k = (x - (L - TAIL)) / TAIL
        return 0.55 + 0.45 * math.sqrt(max(0.0, 1 - k * k))
    return 1.0


def _section(x, theta):
    """A point on the body's surface: theta 0 = right side, pi/2 = top."""
    s = _scale(x)
    c, sn = math.cos(theta), math.sin(theta)
    z = HALF_W * s * math.copysign(abs(c) ** (2 / ROUND), c)
    y = AXIS_Y + HALF_H * s * math.copysign(abs(sn) ** (2 / ROUND), sn)
    floor = SKIRT_Y + (AXIS_Y - SKIRT_Y) * (1 - s) ** 2
    return (x, max(y, floor), z)


STATIONS = ([NOSE * (1 - math.cos(i / 10 * math.pi / 2)) for i in range(11)]
            + [NOSE + (L - TAIL - NOSE) * i / 7 for i in range(1, 8)]
            + [L - TAIL + TAIL * math.sin(i / 6 * math.pi / 2) for i in range(1, 7)])
SEGS = 24
RINGS = [[_section(x, 2 * math.pi * j / SEGS) for j in range(SEGS)] for x in STATIONS]


def _body_faces():
    faces = []
    for i in range(len(RINGS) - 1):
        a, b = RINGS[i], RINGS[i + 1]
        for j in range(SEGS):
            k = (j + 1) % SEGS
            quad = [a[j], a[k], b[k], b[j]]
            theta = 2 * math.pi * (j + 0.5) / SEGS
            sn = math.sin(theta)
            color = "roof" if sn > 0.82 else "skirt" if sn < -0.35 else "body"
            faces.append((quad, color))
    faces.append((RINGS[-1][::-1], "roof"))  # tail cap
    return faces


BODY = _body_faces()

# the cowcatcher: a slanted plow under the nose
PILOT = [
    ([(-0.5, 0.15, -1.15), (-0.5, 0.15, 1.15), (1.4, 1.25, 1.3), (1.4, 1.25, -1.3)], "steel"),
    ([(-0.5, 0.15, 1.15), (1.4, 0.15, 1.3), (1.4, 1.25, 1.3)], "steello"),
    ([(-0.5, 0.15, -1.15), (1.4, 1.25, -1.3), (1.4, 0.15, -1.3)], "steello"),
]
WHEELS = [x for x in (3.2, 4.6, 7.5, 9.0, 12.5, 14.0, 16.0)]
WHEEL_R = 0.48
STRIPES = [(0.18, "stripe", 0.11), (0.02, "stripe2", 0.07), (-0.14, "stripe", 0.11)]

# neon smoke streaming back over the top: (color, start, pull, curl center,
# curl radius, entry angle, turn, sideways offset), in train-length units with
# v measured down from the curls (body top is v = 0.30)
SWIRLS = [
    ("magenta", (0.13, 0.30), (0.12, 0.13), (0.28, 0.095), 0.055, math.pi / 2, -1, -0.55),
    ("yellow", (0.16, 0.30), (0.26, 0.15), (0.50, 0.080), 0.065, math.pi / 2, -1, -0.15),
    ("pink", (0.19, 0.30), (0.42, 0.22), (0.72, 0.100), 0.060, math.pi / 2, -1, 0.25),
    ("orange", (0.22, 0.30), (0.60, 0.28), (0.93, 0.160), 0.050, -math.pi / 2, 1, 0.6),
]
SWIRL_UP = 0.62  # how tall the smoke is, relative to the train's length
TOP_Y = AXIS_Y + HALF_H


def _swirl_local(spec, loop):
    _, p0, p1, center, rad, a0, turn, side = spec
    sway = 0.010 * math.sin(2 * math.pi * loop + center[0] * 9)
    cx, cy = center[0], center[1] + sway
    tx, ty = turn * -math.sin(a0), turn * math.cos(a0)
    entry = (cx + rad * math.cos(a0), cy + rad * math.sin(a0))
    p2 = (entry[0] - tx * 0.12, entry[1] - ty * 0.12)
    pts = bezier(p0, (p1[0], p1[1] + sway / 2), p2, entry, 30)
    for i in range(1, 41):
        f = i / 40
        a = a0 + turn * f * 1.7 * math.pi
        r = rad * (1 - 0.65 * f)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return [(u * L, TOP_Y + (0.30 - v) * L * SWIRL_UP, side * (0.3 + u)) for u, v in pts]


def _ribbon_local(loop):
    top, bot = [], []
    for i in range(31):
        k = i / 30
        u = 0.15 + 0.7 * k
        wave = 0.010 * math.sin(11 * u - 4 * math.pi * loop)
        tv = 0.20 - 0.10 * math.sin(math.pi * k * 0.9) + wave
        bv = tv + 0.05 * (1 - 0.6 * k) + 0.015
        top.append((u, tv))
        bot.append((u, min(bv, 0.30)))
    to3 = lambda u, v: (u * L, TOP_Y + (0.30 - v) * L * SWIRL_UP, 0.0)
    return [to3(u, v) for u, v in top], [to3(u, v) for u, v in bot]


CLOUDS = [(x, 0.45 + 0.1 * (i % 2), 0.42 + 0.12 * ((i * 7) % 3) / 2)
          for i, x in enumerate([5.0, 6.3, 10.2, 11.2, 17.2, 18.4, 19.5])]


# ---------------------------------------------------------------- the track


class Path:
    """The track's center line: a long straight run from far away heading toward
    the camera, a curve, then a straight run across the screen to the left."""

    def __init__(self, z_near, x_turn, x_exit, far, radius=16.0):
        self.pts = []
        h0 = math.atan2(-1.0, -0.3)  # heading at the start: toward us, at an angle
        h1 = math.pi  # heading at the end: left
        # walk backward from the end of the curve
        p = (x_turn, z_near)
        back = [p]
        dh = (h1 - (h0 + 2 * math.pi)) if h0 < 0 else h1 - h0
        steps = 60
        arc = radius * abs(dh)
        for i in range(steps):
            h = h1 - dh * (i + 0.5) / steps
            p = (p[0] - math.cos(h) * arc / steps, p[1] - math.sin(h) * arc / steps)
            back.append(p)
        n = int(far / 2.0)
        for i in range(n):
            p = (p[0] - math.cos(h0) * 2.0, p[1] - math.sin(h0) * 2.0)
            back.append(p)
        self.pts = back[::-1]
        self.s_curve_end = 0.0
        fwd = [(x_turn - k * 1.0, z_near) for k in range(1, int(x_turn - x_exit) + 2)]
        self.s = [0.0]
        for a, b in zip(self.pts, self.pts[1:]):
            self.s.append(self.s[-1] + math.dist(a, b))
        self.s_curve_end = self.s[-1]
        for b in fwd:
            self.s.append(self.s[-1] + math.dist(self.pts[-1], b))
            self.pts.append(b)
        self.length = self.s[-1]

    def at(self, s):
        """(X, Z) at distance s along the track (extrapolated past the ends)."""
        pts, ss = self.pts, self.s
        if s <= 0:
            (x0, z0), (x1, z1) = pts[0], pts[1]
            d = math.dist(pts[0], pts[1])
            return (x0 + (x0 - x1) * -s / d, z0 + (z0 - z1) * -s / d)
        if s >= ss[-1]:
            (x0, z0), (x1, z1) = pts[-2], pts[-1]
            d = math.dist(pts[-2], pts[-1])
            return (x1 + (x1 - x0) * (s - ss[-1]) / d, z1 + (z1 - z0) * (s - ss[-1]) / d)
        lo, hi = 0, len(ss) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if ss[mid] <= s:
                lo = mid
            else:
                hi = mid
        f = (s - ss[lo]) / ((ss[hi] - ss[lo]) or 1)
        (x0, z0), (x1, z1) = pts[lo], pts[hi]
        return (x0 + (x1 - x0) * f, z0 + (z1 - z0) * f)


class Camera:
    def __init__(self, f, cx, hy, height):
        self.f, self.cx, self.hy, self.h = f, cx, hy, height

    def project(self, p):
        x, y, z = p
        z = max(z, 0.5)
        return (self.cx + self.f * x / z, self.hy + self.f * (self.h - y) / z)

    def eye(self):
        return (0.0, self.h, 0.0)


class Pose:
    """Where the train is: nose on the track at s. The body bends with the
    track, each slice of it sitting on the rails where it is."""

    def __init__(self, path, s):
        self.path, self.s = path, s
        self._frames = {}

    def frame(self, x):
        key = round(x * 4) / 4
        fr = self._frames.get(key)
        if fr is None:
            at = self.s - key
            (x0, z0), (x1, z1) = self.path.at(at - 0.3), self.path.at(at + 0.3)
            d = _norm((x1 - x0, 0.0, z1 - z0))
            cx, cz = self.path.at(at)
            fr = ((cx, cz), d, (-d[2], 0.0, d[0]))
            self._frames[key] = fr
        return fr

    def world(self, p):
        x, y, z = p
        (cx, cz), _, r = self.frame(x)
        return (cx + r[0] * z, y, cz + r[2] * z)

    def normal(self, v, x=L / 2):
        vx, vy, vz = v
        _, f, r = self.frame(x)
        return (-f[0] * vx + r[0] * vz, vy, -f[2] * vx + r[2] * vz)

    @property
    def right(self):
        return self.frame(L / 2)[2]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _shade(color, n):
    lit = max(0.0, _dot(n, LIGHT))
    tone = 0.72 if lit < 0.25 else 0.86 if lit < 0.6 else 1.0  # three cartoon tones
    return tuple(int(c * tone) for c in COL[color]) + (255,)


def _soft(layer, radius):
    f = 4
    small = layer.resize((max(1, layer.width // f), max(1, layer.height // f)), Image.BILINEAR)
    small = small.filter(ImageFilter.GaussianBlur(max(1, radius / f)))
    return small.resize(layer.size, Image.BILINEAR)


def anchor(cam, pose):
    """Screen point and depth of the middle of the train (for moving keyframes)."""
    w = pose.world((L / 2, AXIS_Y, 0.0))
    return cam.project(w), w[2]


def render(cam, pose, loop):
    """Draw the train as the camera sees it. Returns (image, left, top) in
    screen pixels, cropped to the train."""
    eye = cam.eye()
    center = pose.world((L / 2, AXIS_Y, 0.0))
    near_side = 1 if _dot(_sub(eye, center), pose.right) > 0 else -1
    zc = max(center[2], 1.0)
    px_per_m = cam.f / zc

    def P(p):  # local point -> supersampled screen point
        x, y = cam.project(pose.world(p))
        return (x * SS, y * SS)

    # everything in screen space first, to find the crop box
    body = []
    for quad, color in BODY + PILOT:
        wq = [pose.world(p) for p in quad]
        n = _norm(_cross(_sub(wq[1], wq[0]), _sub(wq[2], wq[0])))
        if n == (0.0, 0.0, 0.0) and len(wq) == 4:
            n = _norm(_cross(_sub(wq[2], wq[1]), _sub(wq[3], wq[1])))
        lm = tuple(sum(c) / len(quad) for c in zip(*quad))  # middle, on the train
        if color in ("body", "roof", "skirt"):
            out = (1.0, 0.0, 0.0) if lm[0] > L - 0.01 else (0.0, lm[1] - AXIS_Y, lm[2])
        else:
            out = (lm[0] - 0.5, lm[1] - 0.7, lm[2])  # away from the plow's middle
        if _dot(n, pose.normal(out, lm[0])) < 0:
            n = tuple(-a for a in n)
        mid = pose.world(lm)
        if _dot(n, _sub(eye, mid)) <= 0 and color in ("body", "roof", "skirt"):
            continue
        body.append((math.dist(mid, eye), [P(p) for p in quad], _shade(color, n)))
    body.sort(key=lambda b: -b[0])

    def side_items(side):
        items = []
        for wx in WHEELS:
            ring = [(wx + WHEEL_R * math.cos(a), WHEEL_R + WHEEL_R * math.sin(a), side * 1.15)
                    for a in [2 * math.pi * k / 14 for k in range(14)]]
            items.append(("poly", [P(p) for p in ring], COL["wheel"] + (255,)))
        for i, (cx_, cy_, r) in enumerate(CLOUDS):
            r *= 1 + 0.12 * math.sin(2 * math.pi * loop + i * 1.7)
            w = pose.world((cx_, cy_, side * (HALF_W + 0.35)))
            x, y = cam.project(w)
            rp = r * cam.f / max(w[2], 1.0) * SS
            items.append(("cloud", (x * SS, y * SS, rp), None))
        return items

    far_items, near_items = side_items(-near_side), side_items(near_side)

    swirls = [([P(p) for p in _swirl_local(spec, loop)], spec[0]) for spec in SWIRLS]
    rib_top, rib_bot = _ribbon_local(loop)
    ribbon = [P(p) for p in rib_top + rib_bot[::-1]]
    rib_hi = [P(p) for p in rib_top[2:-2]]

    # speed stripes along the sides, where they face the camera
    stripes = []
    for yn, color, width in STRIPES:
        for side in (1, -1):
            theta = math.asin(yn) if side > 0 else math.pi - math.asin(yn)
            seg = []
            for x in STATIONS[2:-1]:
                p = _section(x, theta)
                wn = pose.normal((0.0, math.sin(theta), math.cos(theta)), x)
                wp = pose.world(p)
                if _dot(wn, _sub(eye, wp)) > 0:
                    seg.append(P(p))
                elif seg:
                    stripes.append((seg, color, width))
                    seg = []
            if seg:
                stripes.append((seg, color, width))

    # cab windows up behind the nose, both sides
    windows = []
    for side in (1, -1):
        for x0_, x1_ in ((3.3, 4.5), (4.7, 5.6)):
            th0, th1 = (0.62, 1.0) if side > 0 else (math.pi - 1.0, math.pi - 0.62)
            quad = [_section(x0_, th0), _section(x1_, th0), _section(x1_, th1), _section(x0_, th1)]
            quad = [(x, AXIS_Y + (y - AXIS_Y) * 1.01, z * 1.01) for x, y, z in quad]
            thm = (th0 + th1) / 2
            wn = pose.normal((0.0, math.sin(thm), math.cos(thm)), (x0_ + x1_) / 2)
            if _dot(wn, _sub(eye, pose.world(quad[0]))) > 0:
                windows.append([P(p) for p in quad])

    # headlight on the nose
    lamp_p = (0.35, AXIS_Y + 0.45, 0.0)
    lamp_w = pose.world(lamp_p)
    lamp_n = pose.normal(_norm((-0.85, 0.5, 0.0)), 0.35)
    lamp = None
    if _dot(lamp_n, _sub(eye, lamp_w)) > 0:
        lx, ly = P(lamp_p)
        lamp = (lx, ly, 0.42 * cam.f / max(lamp_w[2], 1.0) * SS)

    # crop box
    xs, ys = [], []
    for _, pts, _ in body:
        for x, y in pts:
            xs.append(x)
            ys.append(y)
    for pts, _ in swirls:
        for x, y in pts:
            xs.append(x)
            ys.append(y)
    for kind, data, _ in far_items + near_items:
        if kind == "cloud":
            x, y, r = data
            xs += [x - r, x + r]
            ys += [y - r, y + r]
    pad = int(px_per_m * SS * 0.8) + 8
    x0, y0 = int(min(xs)) - pad, int(min(ys)) - pad
    x1, y1 = int(max(xs)) + pad, int(max(ys)) + pad
    w, h = max(2, x1 - x0), max(2, y1 - y0)
    if w * h > 6000 * 3000:  # too close to draw sensibly
        w, h = min(w, 6000), min(h, 3000)

    def T(pts):
        return [(x - x0, y - y0) for x, y in pts]

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ol = max(2, int(px_per_m * SS * 0.09))

    def draw_cloud(x, y, r):
        x, y = x - x0, y - y0
        d.ellipse([x - r, y - r, x + r, y + r], fill=COL["smoke"] + (255,), outline=INK, width=ol)
        d.ellipse([x - r * 0.45, y + r * 0.05, x + r * 0.75, y + r * 0.7], fill=COL["smokelo"] + (255,))

    def draw_items(items):
        for kind, data, color in items:
            if kind == "poly":
                d.polygon(T(data), fill=color, outline=INK, width=max(1, ol // 2))
            else:
                draw_cloud(*data)

    draw_items(far_items)

    # body: a thick ink silhouette first, then the faces over it
    for _, pts, _ in body:
        tp = T(pts)
        d.line(tp + [tp[0]], fill=INK, width=ol * 2, joint="curve")
    for _, pts, color in body:
        d.polygon(T(pts), fill=color, outline=color, width=1)
    for pts, color, width in stripes:
        if len(pts) > 1:
            d.line(T(pts), fill=COL[color] + (255,), width=max(1, int(px_per_m * SS * width)),
                   joint="curve")
    for quad in windows:
        d.polygon(T(quad), fill=(45, 50, 90, 255))
        tq = T(quad)
        d.line(tq + [tq[0]], fill=INK, width=max(1, ol // 2), joint="curve")
        (ax_, ay_), (bx_, by_) = tq[0], tq[2]
        d.line([(ax_ * 0.7 + bx_ * 0.3, ay_ * 0.7 + by_ * 0.3), (ax_ * 0.45 + bx_ * 0.55, ay_ * 0.45 + by_ * 0.55)],
               fill=(150, 170, 230, 255), width=max(1, ol // 2))
    if lamp:
        lx, ly, lr = lamp
        lx, ly = lx - x0, ly - y0
        glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([lx - lr * 3, ly - lr * 3, lx + lr * 3, ly + lr * 3],
                                     fill=COL["lamp"] + (120,))
        img.alpha_composite(_soft(glow, lr * 1.5))
        d.ellipse([lx - lr * 1.35, ly - lr * 1.35, lx + lr * 1.35, ly + lr * 1.35],
                  fill=COL["steel"] + (255,), outline=INK, width=ol)
        d.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=COL["lamp"] + (255,), outline=INK,
                  width=max(1, ol // 2))

    draw_items(near_items)

    # smoke: the ribbon, then glowing neon tubes
    d.polygon(T(ribbon), fill=COL["ribbon"] + (255,), outline=INK, width=ol)
    d.line(T(rib_hi), fill=COL["ribbonhi"] + (255,), width=max(1, int(px_per_m * SS * 0.12)),
           joint="curve")
    tube = max(2, int(px_per_m * SS * 0.2))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for pts, color in swirls:
        gd.line(T(pts), fill=COL[color] + (150,), width=tube * 3, joint="curve")
    img.alpha_composite(_soft(glow, tube * 1.6))
    for pts, color in swirls:
        d.line(T(pts), fill=INK, width=tube + 2 * max(1, ol // 2), joint="curve")
        d.line(T(pts), fill=COL[color] + (255,), width=tube, joint="curve")
        hi = tuple(min(255, c + (255 - c) * 2 // 3) for c in COL[color])
        d.line(T(pts), fill=hi + (255,), width=max(1, tube // 3), joint="curve")

    out = img.resize((max(1, w // SS), max(1, h // SS)), Image.LANCZOS)
    return out, x0 / SS, y0 / SS


def track_image(cam, path, width, height):
    """The rails and ties in perspective, full screen."""
    img = Image.new("RGBA", (width * SS, height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    gauge = 0.75
    s, step = -L, 1.1
    rails = ([], [])
    while s < path.length + 30:
        (x0, z0), (x1, z1) = path.at(s), path.at(s + 0.5)
        dx, dz = x1 - x0, z1 - z0
        m = math.hypot(dx, dz) or 1
        nx, nz = -dz / m, dx / m
        a = (x0 + nx * gauge, 0.0, z0 + nz * gauge)
        b = (x0 - nx * gauge, 0.0, z0 - nz * gauge)
        if z0 > 1.5:
            pa, pb = cam.project(a), cam.project(b)
            wt = max(1, int(0.22 * cam.f / z0 * SS))
            ta = (a[0] + nx * 0.35, 0, a[2] + nz * 0.35)
            tb = (b[0] - nx * 0.35, 0, b[2] - nz * 0.35)
            qa, qb = cam.project(ta), cam.project(tb)
            if cam.f * step / z0 > 3.5:  # skip ties that would pile up in the distance
                d.line([(qa[0] * SS, qa[1] * SS), (qb[0] * SS, qb[1] * SS)],
                       fill=COL["tie"] + (255,), width=wt)
            rails[0].append((pa[0] * SS, pa[1] * SS, z0))
            rails[1].append((pb[0] * SS, pb[1] * SS, z0))
        s += step
    for rail in rails:
        for (xa, ya, za), (xb, yb, _) in zip(rail, rail[1:]):
            d.line([(xa, ya), (xb, yb)], fill=COL["rail"] + (255,),
                   width=max(1, int(0.1 * cam.f / za * SS)))
    return img.resize((width, height), Image.LANCZOS)
