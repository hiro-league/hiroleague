"""Crop a reference image, enlarge it and draw a labelled pixel grid on it, for reading measures off by eye.
usage: grid_crop.py image out.png x0 y0 x1 y1 zoom step [gamma]"""
import sys
from PIL import Image, ImageDraw

src, out = sys.argv[1], sys.argv[2]
x0, y0, x1, y1 = map(int, sys.argv[3:7])
zoom, step = float(sys.argv[7]), int(sys.argv[8])
gamma = float(sys.argv[9]) if len(sys.argv) > 9 else 1.0
im = Image.open(src).convert("RGB").crop((x0, y0, x1, y1))
if gamma != 1.0:
    im = im.point(lambda v: int(255 * (v / 255) ** (1 / gamma)))
im = im.resize((int(im.width * zoom), int(im.height * zoom)), Image.LANCZOS)
d = ImageDraw.Draw(im)
for x in range((x0 // step + 1) * step, x1, step):
    px = (x - x0) * zoom
    d.line([(px, 0), (px, im.height)], fill=(255, 255, 255) if x % (step * 2) == 0 else (120, 120, 120), width=1)
    d.text((px + 2, 2), str(x), fill=(255, 255, 0))
for y in range((y0 // step + 1) * step, y1, step):
    py = (y - y0) * zoom
    d.line([(0, py), (im.width, py)], fill=(255, 255, 255) if y % (step * 2) == 0 else (120, 120, 120), width=1)
    d.text((2, py + 2), str(y), fill=(255, 255, 0))
im.save(out)
