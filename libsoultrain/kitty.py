"""The cartoon show, for terminals that speak the kitty graphics protocol.

The train frames and the sign are sent to the terminal once; after that each
tick only moves, scales and crops them, which is cheap enough for 30 fps.
"""

import base64
import fcntl
import io
import os
import select
import struct
import sys
import termios
import threading
import time
import tty

from . import APPROACH_SECS, CROSS_SECS, FPS

SIGN, FIRST_KEY = 2, 100  # image ids


def _read_until(fd, done, timeout):
    data = b""
    end = time.monotonic() + timeout
    while not done(data):
        left = end - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            break
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        data += chunk
    return data


def probe():
    """(cols, rows, cell_w, cell_h) if the terminal can show kitty graphics, else None."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        # a graphics query, then a device attributes query every terminal answers
        os.write(sys.stdout.fileno(), b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\\x1b[c")
        reply = _read_until(fd, lambda d: d.rstrip().endswith(b"c") and b"\x1b[?" in d, 1.0)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    if b"_Gi=31;OK" not in reply:
        return None
    rows, cols, xpix, ypix = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
    if not (rows and cols and xpix and ypix):
        return None
    return cols, rows, xpix / cols, ypix / rows


class Kitty:
    def __init__(self):
        self.out = sys.stdout.buffer

    def write(self, data):
        self.out.write(data)

    def flush(self):
        self.out.flush()

    def cmd(self, keys, payload=b""):
        self.write(b"\x1b_G" + keys.encode() + (b";" + payload if payload else b"") + b"\x1b\\")

    def send_png(self, keys, img):
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        data = base64.standard_b64encode(buf.getvalue())
        chunks = [data[i:i + 4096] for i in range(0, len(data), 4096)] or [b""]
        for n, chunk in enumerate(chunks):
            more = 1 if n < len(chunks) - 1 else 0
            self.cmd((keys + "," if n == 0 else "") + f"m={more}", chunk)

    def place(self, image, x, y, w, h, img_w, img_h, cols, rows, cw, ch, z, crop_w=None,
              crop_h=None):
        """Show the image scaled to w x h pixels with its top left at (x, y), clipped
        to the screen. crop_w / crop_h keep only that much of the image's left / top."""
        sw, sh = cols * cw, rows * ch
        src_w = img_w if crop_w is None else crop_w
        src_h = img_h if crop_h is None else crop_h
        x1 = min(sw, x + w * src_w / img_w)
        x0 = max(0.0, x)
        y0, y1 = max(0.0, y), min(sh, y + h * src_h / img_h)
        if x1 - x0 < 1 or y1 - y0 < 1:
            self.cmd(f"a=d,d=i,i={image},q=2")
            return
        fx, fy = img_w / w, img_h / h  # source pixels per screen pixel
        sx, sy = (x0 - x) * fx, (y0 - y) * fy
        swp, shp = (x1 - x0) * fx, (y1 - y0) * fy
        col, row = int(x0 // cw), int(y0 // ch)
        off_x, off_y = int(x0 - col * cw), int(y0 - row * ch)
        c = max(1, round((x1 - x0 + off_x) / cw))
        r = max(1, round((y1 - y0 + off_y) / ch))
        self.write(f"\x1b[{row + 1};{col + 1}H".encode())
        self.cmd(f"a=p,i={image},p=1,x={int(sx)},y={int(sy)},w={max(1, int(swp))},"
                 f"h={max(1, int(shp))},X={off_x},Y={off_y},c={c},r={r},C=1,z={z},q=2")


def run(size):
    from . import cartoon, streamliner as S

    cols, rows, cw, ch = size
    sw, sh = cols * cw, rows * ch

    # layout: the sign across the top, the train's near run along the bottom
    sign_h = int(min(sh * 0.22, sw * 0.12))
    rail_y = sh - ch * 1.2
    z_near = 32.0
    smoke_top = S.TOP_Y + 0.30 * S.L * S.SWIRL_UP + 1.0  # meters above the rail
    # the sign sits on top of the train, a little behind the smoke
    f = min(0.74 * sw * z_near / S.L, (rail_y - sign_h * 0.6 - ch) * z_near / smoke_top)
    cam_h = 6.0
    cam = S.Camera(f, sw / 2, rail_y - f * cam_h / z_near, cam_h)
    x_left = -(sw / 2) / f * z_near
    path = S.Path(z_near, x_turn=x_left * 0.3, x_exit=x_left - S.L - 6, far=280, radius=11.0)

    # nose position along the track over time: fast while far away, easing
    # into the curve, then a steady run across
    s_a, s_end = path.s_curve_end, path.length
    cross = CROSS_SECS + 1.8  # the cartoon lingers a little longer
    v_c = (s_end - s_a) / cross
    b = (v_c * APPROACH_SECS - s_a) / APPROACH_SECS ** 2
    a = v_c - 2 * b * APPROACH_SECS
    moving = APPROACH_SECS + cross

    def s_at(t):
        if t < APPROACH_SECS:
            return a * t + b * t * t
        return s_a + v_c * (t - APPROACH_SECS)

    keys = 48
    key_t = [moving * i / (keys - 1) for i in range(keys)]
    frames = [None] * keys  # (image, left, top, anchor_x, anchor_y, depth)

    def render_all():
        for i, t in enumerate(key_t):
            pose = S.Pose(path, s_at(t))
            img, x, y = S.render(cam, pose, (t * 0.8) % 1.0)
            (ax, ay), depth = S.anchor(cam, pose)
            frames[i] = (img, x, y, ax, ay, depth)

    k = Kitty()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    k.write(b"\x1b[?1049h\x1b[?25l\x1b[2J")
    try:
        tty.setcbreak(fd)
        worker = threading.Thread(target=render_all, daemon=True)
        worker.start()
        sign = cartoon.sign_image(sign_h)
        curl_top = cam.project((0.0, S.TOP_Y + 0.30 * S.L * S.SWIRL_UP, z_near))[1]
        sign_y = max(0.0, curl_top - sign.height * 0.4)
        # the train's roofline when it's broadside: the sign hides below it
        roof_y = cam.project((0.0, S.TOP_Y, z_near))[1]

        def first_time(local_x, screen_x, t0):
            # when that point of the train first gets left of screen_x
            t = t0
            while t < moving:
                w = S.Pose(path, s_at(t)).world((local_x, S.AXIS_Y, 0.0))
                if cam.project(w)[0] <= screen_x:
                    return t
                t += 1 / FPS
            return moving

    
        SIGN_ON = first_time(S.L / 2, sw / 2 + sign.width * 0.15, APPROACH_SECS * 0.6)
        DROP_AT = first_time(S.L, sw / 2 - sign.width * 0.2, SIGN_ON)
        k.send_png(f"a=t,f=100,i={SIGN},q=2", sign)
        k.flush()

        sent = 0
        shown = None
        start = time.monotonic()
        tick = 0
        total = moving + 0.3
        while True:
            now = time.monotonic() - start
            if now >= total:
                break
            if select.select([fd], [], [], 0)[0] and os.read(fd, 16)[:1] in (b"q", b"\x1b"):
                break

            while sent < keys and frames[sent] is not None:  # hand over new keyframes
                k.send_png(f"a=t,f=100,i={FIRST_KEY + sent},q=2", frames[sent][0])
                sent += 1

            if now < moving and sent:
                pose = S.Pose(path, s_at(now))
                (ax, ay), depth = S.anchor(cam, pose)
                i = min(range(sent), key=lambda j: abs(key_t[j] - now))
                img, x, y, kx, ky, kd = frames[i]
                scale = kd / depth
                image = FIRST_KEY + i
                k.place(image, ax + (x - kx) * scale, ay + (y - ky) * scale,
                        img.width * scale, img.height * scale, img.width, img.height,
                        cols, rows, cw, ch, 0)
                if shown is not None and shown != image:
                    k.cmd(f"a=d,d=i,i={shown},q=2")
                shown = image
            elif shown is not None:
                k.cmd(f"a=d,d=i,i={shown},q=2")
                shown = None

            # the sign rises from behind the train as it goes broadside, and
            # sinks back behind it as the train leaves
            if now < SIGN_ON:
                y = None
            elif now < DROP_AT:
                p = min(1.0, (now - SIGN_ON) / 0.8)
                p = 1 + 2.2 * (p - 1) ** 3 + 1.2 * (p - 1) ** 2  # ease out, small overshoot
                y = roof_y + (sign_y - roof_y) * p
            else:
                p = min(1.0, (now - DROP_AT) / 0.7)
                y = sign_y + (roof_y - sign_y) * p * p
            if y is not None and roof_y - y > 1:
                k.place(SIGN, (sw - sign.width) / 2, y, sign.width, sign.height,
                        sign.width, sign.height, cols, rows, cw, ch, -1,
                        crop_h=min(sign.height, int(roof_y - y)))
            else:
                k.cmd(f"a=d,d=i,i={SIGN},q=2")
            k.flush()

            tick += 1
            delay = start + tick / FPS - time.monotonic()
            if delay > 0:
                time.sleep(delay)
    finally:
        k.cmd("a=d,d=A,q=2")
        k.write(b"\x1b[?25h\x1b[?1049l")
        k.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return True
