"""Put a render of the built head next to Michel's image, or lay one over the other.

usage: compare.py side  reference.png render.png out.png [x0 y0 x1 y1]   the two side by side (same crop)
       compare.py over  reference.png render.png out.png [x0 y0 x1 y1]   the render's edges drawn on the reference
       compare.py pair  left.png right.png out.png                        any two images side by side, same height
"""
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

mode, a_path, b_path, out = sys.argv[1:5]
a, b = Image.open(a_path).convert("RGB"), Image.open(b_path).convert("RGB")


def label(im, text):
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 11 * len(text) + 16, 30], fill=(0, 0, 0))
    d.text((8, 8), text, fill=(255, 255, 255))
    return im


if mode == "pair":
    h = min(a.height, b.height)
    a = a.resize((round(a.width * h / a.height), h), Image.LANCZOS)
    b = b.resize((round(b.width * h / b.height), h), Image.LANCZOS)
    box = None
else:
    box = tuple(map(int, sys.argv[5:9])) if len(sys.argv) >= 9 else (0, 0, a.width, a.height)
    a, b = a.crop(box), b.crop(box)

if mode in ("side", "pair"):
    sheet = Image.new("RGB", (a.width + b.width + 12, a.height), (40, 40, 40))
    sheet.paste(label(a, "Michel's image"), (0, 0))
    sheet.paste(label(b, "Built in Blender"), (a.width + 12, 0))
    sheet.save(out)
else:
    edges = b.convert("L").filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)
    green = Image.new("RGB", a.size, (0, 255, 80))
    a.paste(green, (0, 0), edges)
    a.save(out)
