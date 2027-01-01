"""Write 192 and 512 PNG icons, including maskable versions, for the web app manifest."""

import os

from PIL import Image, ImageDraw, ImageFont


def _font(size):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _draw_icon(size, maskable=False):
    img = Image.new("RGB", (size, size), (25, 26, 26))
    draw = ImageDraw.Draw(img)
    pad = int(size * (0.18 if maskable else 0.08))
    draw.rounded_rectangle((pad, pad, size - pad, size - pad), radius=int(size * 0.18), fill=(32, 34, 34))
    cx = cy = size // 2
    r = int(size * 0.16)
    draw.ellipse((cx - r, cy - r - int(size * 0.06), cx + r, cy + r - int(size * 0.06)), fill=(32, 184, 205))
    font = _font(max(18, size // 8))
    label = "si"
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2, size * 0.62), label, font=font, fill=(232, 232, 230))
    return img


def write_icons(root):
    out = os.path.join(root, "icons")
    os.makedirs(out, exist_ok=True)
    written = []
    for size in (192, 512):
        for maskable, name in ((False, f"icon-{size}.png"), (True, f"icon-{size}-maskable.png")):
            path = os.path.join(out, name)
            _draw_icon(size, maskable=maskable).save(path, "PNG", optimize=True)
            written.append(path)
    apple = os.path.join(root, "apple-touch-icon.png")
    _draw_icon(180, maskable=False).save(apple, "PNG", optimize=True)
    written.append(apple)
    return written
