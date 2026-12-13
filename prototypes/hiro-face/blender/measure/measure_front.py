"""Measure Michel's front image: each coloured segment's bounds, the screen, the strip, the cups. Prints pixels."""
import sys
import numpy as np
from PIL import Image
import colorsys

im = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(float) / 255
h, w, _ = im.shape
r, g, b = im[..., 0], im[..., 1], im[..., 2]
mx, mn = im.max(-1), im.min(-1)
sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
hue = np.zeros_like(mx)
d = np.maximum(mx - mn, 1e-6)
hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60

def box(mask, name):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        print(name, "none"); return
    print(f"{name}: x {xs.min()}..{xs.max()}  y {ys.min()}..{ys.max()}  n={len(xs)}")

col = (sat > 0.6) & (mx > 0.35)
box(col & (hue > 345) | col & (hue < 8), "red")
box(col & (hue >= 12) & (hue < 30), "orange")
box(col & (hue >= 36) & (hue < 52), "yellow/amber")
box(col & (hue >= 150) & (hue < 172), "green")
box(col & (hue >= 176) & (hue < 192), "cyan")
box(col & (hue >= 192) & (hue < 215), "blue")
