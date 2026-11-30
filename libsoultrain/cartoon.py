"""Cartoon pictures of the train and the sign, drawn with Pillow.

The train uses the same layout as the ASCII one (see __init__.py), but drawn
as a picture: dark outlines, shading, glowing neon smoke and a headlight beam.
"""

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import (AXLE_V, DRIVER_R, DRIVERS, RAIL_V, SMALL_WHEELS, STACK_TOP,
               SWIRLS, swirl_points)

# the picture covers this much of the world (rails stick out at both ends)
U0, U1 = -0.12, 1.12
V0, V1 = -0.045, 0.575
SS = 2  # draw at twice the size and shrink, for smooth edges

INK = (28, 14, 38, 255)
RGB = {
    "magenta": (255, 60, 200), "yellow": (255, 225, 60), "pink": (255, 110, 170),
    "orange": (255, 150, 40), "ribbon": (165, 25, 45), "ribbonhi": (215, 60, 75),
    "body": (150, 120, 200), "bodyhi": (195, 175, 235), "bodylo": (95, 70, 140),
    "gold": (245, 190, 60), "steel": (120, 125, 145), "steelhi": (175, 180, 200),
    "steello": (70, 72, 90), "red": (215, 45, 60), "redlo": (150, 25, 40),
    "lamp": (255, 240, 150), "wheel": (205, 40, 50), "smoke": (250, 250, 255),
    "smokelo": (200, 205, 225), "tie": (110, 70, 50), "coal": (40, 35, 45),
}

SIGN_FONT = "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf"


def c(name, alpha=255):
    return RGB[name] + (alpha,)


class Pen:
    """Draws in world units on an image `width` pixels wide."""

    def __init__(self, width):
        self.k = width * SS / (U1 - U0)
        self.w = int(round((U1 - U0) * self.k))
        self.h = int(round((V1 - V0) * self.k))
        self.img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self.ol = max(2, int(self.k * 0.0055))  # outline width

    def p(self, u, v):
        return ((u - U0) * self.k, (v - V0) * self.k)

    def box(self, u0, v0, u1, v1):
        (x0, y0), (x1, y1) = self.p(u0, v0), self.p(u1, v1)
        return [x0, y0, x1, y1]

    def n(self, x):
        return x * self.k

    def rect(self, u0, v0, u1, v1, fill, radius=0.0, outline=True):
        self.d.rounded_rectangle(self.box(u0, v0, u1, v1), radius=self.n(radius),
                                 fill=fill, outline=INK if outline else None,
                                 width=self.ol if outline else 0)

    def ellipse(self, cu, cv, ru, rv, fill, outline=True):
        self.d.ellipse(self.box(cu - ru, cv - rv, cu + ru, cv + rv), fill=fill,
                       outline=INK if outline else None, width=self.ol if outline else 0)

    def poly(self, pts, fill, outline=True):
        self.d.polygon([self.p(u, v) for u, v in pts], fill=fill,
                       outline=INK if outline else None, width=self.ol if outline else 0)

    def line(self, pts, fill, width, outline=True):
        xy = [self.p(u, v) for u, v in pts]
        if outline:
            self.d.line(xy, fill=INK, width=int(self.n(width)) + 2 * self.ol, joint="curve")
        self.d.line(xy, fill=fill, width=max(1, int(self.n(width))), joint="curve")


def soft(layer, radius):
    """Blur a layer cheaply: shrink, blur, grow back."""
    f = 4
    small = layer.resize((max(1, layer.width // f), max(1, layer.height // f)), Image.BILINEAR)
    small = small.filter(ImageFilter.GaussianBlur(max(1, radius / f)))
    return small.resize(layer.size, Image.BILINEAR)


def neon_tubes(pen, tubes, width):
    """Glowing neon tubes: tubes is a list of (points, color)."""
    glow = Image.new("RGBA", pen.img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for pts, color in tubes:
        gd.line([pen.p(u, v) for u, v in pts], fill=RGB[color] + (150,),
                width=int(pen.n(width * 3.2)), joint="curve")
    pen.img.alpha_composite(soft(glow, pen.n(width * 1.6)))
    for pts, color in tubes:
        xy = [pen.p(u, v) for u, v in pts]
        pen.d.line(xy, fill=INK, width=int(pen.n(width)) + 2 * pen.ol, joint="curve")
        pen.d.line(xy, fill=RGB[color] + (255,), width=int(pen.n(width)), joint="curve")
        hi = tuple(min(255, x + (255 - x) * 2 // 3) for x in RGB[color])
        pen.d.line(xy, fill=hi + (255,), width=max(1, int(pen.n(width * 0.35))), joint="curve")


def wheel(pen, wu, wv, wr, phase, spokes):
    pen.ellipse(wu, wv, wr, wr, c("wheel"))
    pen.ellipse(wu, wv, wr * 0.8, wr * 0.8, c("redlo"), outline=False)
    for j in range(spokes):
        a = phase + j * 2 * math.pi / spokes
        pen.line([(wu, wv), (wu + wr * 0.8 * math.cos(a), wv + wr * 0.8 * math.sin(a))],
                 c("steelhi"), wr * 0.09, outline=False)
    pen.ellipse(wu, wv, wr * 0.22, wr * 0.22, c("steel"))


def train_image(width, phase, loop):
    """The train, `width` pixels wide, wheels turned to `phase`.

    loop (0..1) is how far through its cycle the smoke is; 1 looks like 0.
    """
    t = loop * 2 * math.pi / 2.2  # the streamers sway with sin(2.2 t)
    pen = Pen(width)

    # rails and ties
    for i in range(int((U1 - U0) / 0.035) + 1):
        u = U0 + i * 0.035
        pen.rect(u, RAIL_V + 0.004, u + 0.018, RAIL_V + 0.02, c("tie"), outline=False)
    pen.rect(U0, RAIL_V - 0.004, U1, RAIL_V + 0.008, c("steelhi"), outline=False)

    # smoke: a waving red ribbon, then neon streamers out of the stack
    top, bot = [], []
    for i in range(41):
        u = 0.16 + 0.70 * i / 40
        k = i / 40
        wave = 0.010 * math.sin(11 * u - 4 * math.pi * loop)
        tv = 0.095 - 0.07 * math.sin(math.pi * k * 0.9) + wave
        top.append((u, tv))
        bot.append((u, tv + 0.045 * (1 - 0.6 * k) + 0.012))
    pen.poly(top + bot[::-1], c("ribbon"))
    pen.line(top[2:-2], c("ribbonhi"), 0.006, outline=False)
    neon_tubes(pen, [(swirl_points(spec, t), spec[0]) for spec in SWIRLS], 0.011)

    # tender with coal
    for i in range(9):
        pen.ellipse(0.81 + i * 0.022, 0.232, 0.016, 0.014, c("coal"))
    pen.rect(0.79, 0.23, 1.0, 0.435, c("body"), radius=0.015)
    pen.rect(0.80, 0.245, 0.99, 0.265, c("bodyhi"), outline=False)
    pen.rect(0.79, 0.315, 1.0, 0.34, c("gold"))
    pen.rect(0.765, 0.385, 0.80, 0.405, c("steel"))

    # boiler: a shaded cylinder with gold bands
    pen.rect(0.06, 0.235, 0.62, 0.405, c("body"), radius=0.06)
    pen.rect(0.09, 0.250, 0.60, 0.275, c("bodyhi"), radius=0.012, outline=False)
    pen.rect(0.09, 0.370, 0.60, 0.392, c("bodylo"), radius=0.012, outline=False)
    for u in (0.16, 0.26, 0.36, 0.46, 0.56):
        pen.rect(u, 0.236, u + 0.018, 0.404, c("gold"))
    pen.ellipse(0.075, 0.32, 0.03, 0.085, c("steel"))  # smokebox door
    pen.ellipse(0.075, 0.32, 0.012, 0.03, c("steello"), outline=False)

    # smokestack (a flared funnel), domes
    su, sv = STACK_TOP
    pen.poly([(su - 0.05, sv), (su + 0.05, sv), (su + 0.026, sv + 0.06),
              (su + 0.026, 0.245), (su - 0.026, 0.245), (su - 0.026, sv + 0.06)], c("steel"))
    pen.rect(su - 0.055, sv - 0.012, su + 0.055, sv + 0.01, c("steello"), radius=0.006)
    pen.rect(su - 0.016, sv + 0.03, su - 0.006, 0.24, c("steelhi"), outline=False)
    for du, dr in ((0.31, 0.045), (0.45, 0.032)):
        pen.d.pieslice(pen.box(du - dr, 0.245 - dr, du + dr, 0.245 + dr), 180, 360,
                       fill=c("gold"), outline=INK, width=pen.ol)

    # headlight and its beam
    beam = Image.new("RGBA", pen.img.size, (0, 0, 0, 0))
    ImageDraw.Draw(beam).polygon([pen.p(0.07, 0.205), pen.p(-0.12, 0.13), pen.p(-0.12, 0.33),
                                  pen.p(0.07, 0.235)], fill=c("lamp", 70))
    pen.img.alpha_composite(soft(beam, pen.n(0.01)))
    pen.rect(0.06, 0.19, 0.11, 0.245, c("steel"), radius=0.01)
    pen.ellipse(0.07, 0.218, 0.016, 0.022, c("lamp"))

    # cab with a lit window and an overhanging roof
    pen.rect(0.59, 0.14, 0.77, 0.43, c("red"), radius=0.008)
    pen.rect(0.595, 0.36, 0.765, 0.425, c("redlo"), outline=False)
    pen.rect(0.63, 0.19, 0.72, 0.28, c("lamp"), radius=0.012)
    pen.rect(0.565, 0.112, 0.795, 0.148, c("steel"), radius=0.01)

    # running board, cowcatcher, cylinder
    pen.rect(0.05, 0.405, 0.775, 0.428, c("steello"))
    pen.poly([(0.0, RAIL_V), (0.07, 0.405), (0.115, 0.405), (0.115, RAIL_V)], c("steel"))
    for i in range(1, 5):
        f = i / 5
        pen.line([(0.07 * (1 - f) + 0.005, 0.405 + (RAIL_V - 0.405) * f),
                  (0.115, 0.405 + (RAIL_V - 0.405) * f)], c("steello"), 0.004, outline=False)
    pen.rect(0.11, 0.43, 0.18, 0.495, c("steel"), radius=0.012)

    # wheels and the rods that drive them
    for wu, wr in SMALL_WHEELS:
        wheel(pen, wu, AXLE_V + DRIVER_R - wr, wr, phase * DRIVER_R / wr, 6)
    for wu in DRIVERS:
        wheel(pen, wu, AXLE_V, DRIVER_R, phase, 8)
    crank = DRIVER_R * 0.55
    pins = [(wu + crank * math.cos(phase), AXLE_V + crank * math.sin(phase)) for wu in DRIVERS]
    pen.line([(0.18, 0.462), pins[1]], c("steelhi"), 0.011)
    pen.line([pins[0], pins[-1]], c("gold"), 0.013)
    for pu, pv in pins:
        pen.ellipse(pu, pv, 0.009, 0.009, c("steelhi"))

    # steam puffing round the cylinder
    for i, (cu, cv_, cr) in enumerate([(0.15, 0.50, 0.026), (0.195, 0.515, 0.02), (0.12, 0.52, 0.018)]):
        cr *= 1 + 0.15 * math.sin(6 * math.pi * loop + i * 1.7)
        pen.ellipse(cu, cv_, cr, cr, c("smoke"))
        pen.ellipse(cu + cr * 0.2, cv_ + cr * 0.3, cr * 0.55, cr * 0.4, c("smokelo"), outline=False)

    return pen.img.resize((pen.w // SS, pen.h // SS), Image.LANCZOS)


def sign_image(height):
    """SOUL TRAIN as neon tubes, `height` pixels tall (including the glow)."""
    size = height * SS
    font = ImageFont.truetype(SIGN_FONT, int(size * 0.62))
    try:
        font.set_variation_by_name("Black")
    except (OSError, ValueError):
        pass
    text = "SOUL TRAIN"
    stroke = max(2, size // 22)
    l, t, r, b = font.getbbox(text, stroke_width=stroke)
    pad = size // 6
    w, h = r - l + 2 * pad, b - t + 2 * pad
    pos = (pad - l, pad - t)

    def mask(sw):
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).text(pos, text, font=font, fill=255, stroke_width=sw, stroke_fill=255)
        return m

    inner = mask(0)
    outer = mask(stroke)
    core = mask(max(1, stroke // 3))
    tube = ImageChops.subtract(outer, inner)
    hot = ImageChops.subtract(core, inner)

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    glow = Image.new("RGBA", (w, h), (60, 255, 140, 0))
    glow.putalpha(outer.filter(ImageFilter.GaussianBlur(stroke * 2)).point(lambda a: a * 0.8))
    img.alpha_composite(glow)
    img.paste((20, 70, 40, 230), mask=inner)
    img.paste((60, 235, 130, 255), mask=tube)
    img.paste((225, 255, 235, 255), mask=hot)
    return img.resize((w // SS, h // SS), Image.LANCZOS)
