#!/usr/bin/env python3
"""
Prepare the profile portrait for the cosmic SVG banners.

    python3 scripts/prepare_avatar.py assets/avatar_source.jpg

What it does
------------
1. Crops the portrait chest-up / shoulders-up, terminating above the hanging
   ID card, so the card is physically out of frame.
2. Erases the red lanyard straps that cross the collar and shoulders with a
   hole-filling inpaint (nearest-colour propagation + Jacobi relaxation),
   then grafts real shirt grain back over the repair so it is not a flat streak.
3. Grades the frame into a violet/cyan cosmic duotone and fades the background
   into a soft elliptical alpha halo, so the PNG drops straight onto the
   #090714 canvas with no visible rectangle or matte edge.

Output: assets/avatar_clean.png  (640x640 RGBA, transparent halo)
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# Reference frame of the source photo (all geometry below is in these pixels,
# then scaled to whatever resolution the input file happens to have).
REF_W, REF_H = 1066, 1600

# Square crop: x0, y0 as fractions of width/height, side as fraction of width.
# Bottom edge lands at y ~= 866 of 1600 - well above the ID card at y ~= 1180.
CROP = (0.188, 0.116, 0.638)

# Lanyard centre-lines, traced row by row off the photo.
STRAP_LEFT = [
    (508, 652), (492, 672), (480, 694), (465, 716), (456, 740),
    (448, 770), (442, 800), (438, 830), (436, 860), (434, 890),
]
STRAP_RIGHT = [
    (655, 578), (674, 608), (671, 638), (646, 664), (632, 680),
    (616, 696), (600, 710), (572, 740), (545, 770), (523, 800),
    (506, 816), (497, 846), (483, 876), (471, 900), (462, 925),
]
STRAP_WIDTH = 26.0  # reference pixels, generous so the edges go too

OUT = 640          # final file size
VIOLET = np.array([139, 92, 246], np.float32)
CYAN = np.array([56, 189, 248], np.float32)
SHADOW_TINT = np.array([30, 20, 62], np.float32)
HIGH_TINT = np.array([232, 240, 255], np.float32)
DEEP_BG = np.array([12, 8, 28], np.float32)      # backdrop ramp, shadow end
MID_BG = np.array([66, 44, 122], np.float32)     # backdrop ramp, light end


# --------------------------------------------------------------------------- #
# mask
# --------------------------------------------------------------------------- #
def strap_mask(
    size: int, origin: tuple[int, int], scale: float, rgb: np.ndarray
) -> np.ndarray:
    """Soft mask (0..255) of both lanyard straps inside the cropped square."""
    ox, oy = origin
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    width = max(4, int(round(STRAP_WIDTH * scale)))
    for points in (STRAP_LEFT, STRAP_RIGHT):
        pts = [
            (int(round((x - ox) * scale)), int(round((y - oy) * scale)))
            for x, y in points
        ]
        draw.line(pts, fill=255, width=width, joint="curve")
        for px, py in (pts[0], pts[-1]):  # round caps
            draw.ellipse(
                (px - width // 2, py - width // 2, px + width // 2, py + width // 2),
                fill=255,
            )
    band = np.asarray(mask.filter(ImageFilter.MaxFilter(19)), np.float32) > 0

    # The band only *locates* the strap: the actual hole is red trim plus a
    # small margin, so the printed shirt either side of the strap survives.
    red = image_mask_is_red(rgb)
    core = Image.fromarray((red & band).astype(np.uint8) * 255)
    grown = np.asarray(core.filter(ImageFilter.MaxFilter(11)), np.float32) > 0
    hole = grown & band
    hole_img = Image.fromarray(hole.astype(np.uint8) * 255)
    hole_img = hole_img.filter(ImageFilter.MaxFilter(3)).filter(
        ImageFilter.GaussianBlur(1.2)
    )
    return np.asarray(hole_img, np.float32)


def image_mask_is_red(rgb: np.ndarray) -> np.ndarray:
    """Lanyard crimson only: deep red hue, saturated, warm-brown skin excluded."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = rgb.max(axis=2)
    strong = (r > 85) & (r > g * 1.45) & (r > b * 1.35) & ((mx - g) > 38)
    return strong


# --------------------------------------------------------------------------- #
# inpaint
# --------------------------------------------------------------------------- #
def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    return np.roll(np.roll(a, dy, axis=0), dx, axis=1)


def fill_holes(rgb: np.ndarray, hole: np.ndarray, relax: int = 140) -> np.ndarray:
    """Colour-fill `hole` from its boundary, then relax to a smooth surface."""
    img = rgb.astype(np.float32)
    known = ~hole
    if not known.any():
        return rgb

    img[hole] = img[known].mean(axis=0)

    # grow known colour inward one ring at a time (follows local fabric colour)
    for _ in range(160):
        acc = np.zeros_like(img)
        cnt = np.zeros(hole.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            acc += _shift(img, dy, dx) * _shift(known, dy, dx)[..., None]
            cnt += _shift(known, dy, dx)
        new = (cnt > 0) & ~known
        if not new.any():
            break
        img[new] = acc[new] / cnt[new][:, None]
        known |= new

    # Jacobi smoothing pinned to the untouched boundary
    for _ in range(relax):
        acc = np.zeros_like(img)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            acc += _shift(img, dy, dx)
        img[hole] = acc[hole] / 4.0
    return img


def add_grain(rgb: np.ndarray, hole: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Graft the shirt's own high-frequency texture back over the repair."""
    h, w = hole.shape
    py0, py1 = int(h * 0.70), int(h * 0.92)
    px0, px1 = int(w * 0.12), int(w * 0.34)
    patch = rgb[py0:py1, px0:px1]
    if patch.size == 0:
        return rgb
    patch = patch.astype(np.float32)
    grain = patch - np.asarray(
        Image.fromarray(patch.clip(0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(2.0)
        ),
        np.float32,
    )
    gh, gw = grain.shape[:2]
    if gh < 2 or gw < 2:
        return rgb
    yy = np.minimum(np.abs((np.arange(h) % (2 * gh)) - gh), gh - 1)
    xx = np.minimum(np.abs((np.arange(w) % (2 * gw)) - gw), gw - 1)
    tile = grain[yy][:, xx]

    mx = np.asarray(rgb, np.float32)
    shirt = (mx.max(axis=2) > 135) & ((mx.max(axis=2) - mx.min(axis=2)) < 80)
    weight = alpha[..., None] * shirt[..., None] * 1.1
    return (rgb + tile * weight).clip(0, 255)


def match_surroundings(
    filled: np.ndarray, original: np.ndarray, hole: np.ndarray, radius: int = 13
) -> np.ndarray:
    """Pull the repaired band toward the colour of the shirt it sits in."""
    hole_img = Image.fromarray((hole * 255).astype(np.uint8))
    ring = np.asarray(hole_img.filter(ImageFilter.MaxFilter(radius * 2 + 1))) > 0
    ring &= ~hole
    if not ring.any() or not hole.any():
        return filled
    target = original[ring].mean(axis=0)
    current = filled[hole].mean(axis=0)
    shift = (target - current) * 0.62
    out = filled.copy()
    out[hole] = (out[hole] + shift).clip(0, 255)
    return out


# --------------------------------------------------------------------------- #
# grade + halo
# --------------------------------------------------------------------------- #
def cosmic_grade(rgb: np.ndarray) -> np.ndarray:
    """Violet/cyan duotone for the subject, deep-space ramp for the backdrop."""
    size = rgb.shape[0]
    lum_flat = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) / 255.0
    lum = lum_flat.clip(0, 1)[..., None] ** 0.92
    duo = SHADOW_TINT + (HIGH_TINT - SHADOW_TINT) * lum
    graded = rgb * 0.70 + duo * 0.30
    graded = (graded - 128.0) * 1.05 + 128.0

    # The crimson backdrop is a near-exact HSV match for shaded lips and lip
    # line, so colour alone cannot separate them: use a geometric subject matte
    # instead. Everything outside head + neck + shoulders is studio backdrop,
    # rebuilt as a violet nebula; the person keeps their own pixels.
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)

    def inside(cx: float, cy: float, rx: float, ry: float) -> np.ndarray:
        return ((xx - cx * size) / (rx * size)) ** 2 + (
            (yy - cy * size) / (ry * size)
        ) ** 2 < 1.0

    # centres measured off the subject mask of this portrait: head at 0.56/0.40
    # of the square crop, hair above, chest and crossed arms below
    matte = inside(0.562, 0.405, 0.190, 0.300)
    matte |= inside(0.550, 0.830, 0.330, 0.200)
    matte |= inside(0.545, 1.150, 0.720, 0.550)
    matte = np.asarray(
        Image.fromarray((matte * 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(size * 0.022)
        ),
        np.float32,
    ) / 255.0
    bgw = np.clip(1.0 - matte, 0, 1) ** 0.9

    # residual crimson backdrop caught *inside* the silhouette (beside the
    # neck). Maroon has a much lower green/red ratio than shaded skin, and the
    # tight face oval keeps lips and mouth shadow out of the mask.
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = rgb.max(axis=2)
    sat_raw = (mx - rgb.min(axis=2)) / np.maximum(mx, 1)
    face = inside(0.562, 0.445, 0.160, 0.245)
    keep = (1 - face.astype(np.float32))

    crimson = (r > 70) & (g < r * 0.48) & (r > b * 1.10)
    bgw = np.maximum(bgw, crimson.astype(np.float32) * keep * 0.9)

    # the studio's bright neutral stripe also survives inside the head matte:
    # skin is saturated, so a near-greyscale bright pixel up there is backdrop
    grey_band = (sat_raw < 0.26) & (mx > 105) & (yy < 0.50 * size)
    bgw = np.maximum(bgw, grey_band.astype(np.float32) * keep * 0.95)

    # feather the whole weight map so no rectangular studio panel edge survives
    bgw = np.asarray(
        Image.fromarray((bgw * 255).clip(0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(7)
        ),
        np.float32,
    ) / 255.0

    # backdrop becomes a soft nebula: keep the blurred light shape, drop the
    # studio seam, and push it onto the deep-violet ramp
    soft = np.asarray(
        Image.fromarray(graded.clip(0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(size * 0.035)
        ),
        np.float32,
    )
    space = DEEP_BG + (MID_BG - DEEP_BG) * (
        (0.299 * soft[..., 0] + 0.587 * soft[..., 1] + 0.114 * soft[..., 2]) / 255.0
    ).clip(0, 1)[..., None] ** 0.92
    graded = graded * (1 - bgw[..., None]) + space * bgw[..., None]

    # a low violet veil over everything keeps the frame in one palette
    graded = graded * 0.84 + np.array([54, 36, 100], np.float32) * 0.16
    return graded.clip(0, 255)


def elliptical_alpha(size: int) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx, cy = size * 0.535, size * 0.470
    rx, ry = size * 0.450, size * 0.490
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    a = np.clip((1.0 - d) / 0.26, 0.0, 1.0) ** 1.15
    return a


def glow_layer(alpha: np.ndarray) -> np.ndarray:
    """Rim light + halo that hugs the portrait silhouette."""
    size = alpha.shape[0]
    as_img = Image.fromarray((alpha * 255).astype(np.uint8))

    tight = np.asarray(as_img.filter(ImageFilter.GaussianBlur(7)), np.float32) / 255.0
    wide = np.asarray(as_img.filter(ImageFilter.GaussianBlur(26)), np.float32) / 255.0

    rim = np.clip(tight - alpha, 0, 1) * 1.35
    halo = np.clip(wide - alpha, 0, 1) * 1.05

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    t = np.clip(xx / (size - 1), 0, 1)[..., None]  # cyan left -> violet right
    tint = CYAN * (1 - t) + VIOLET * t

    glow = np.zeros((size, size, 4), np.float32)
    glow[..., :3] = tint
    glow[..., 3] = np.clip(halo * 255 + rim * 120, 0, 255)
    return glow


def main() -> None:
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "assets/avatar_source.jpg")
    if not src.exists():
        raise SystemExit(f"source portrait not found: {src}")

    photo = Image.open(src).convert("RGB")
    w, h = photo.size
    sx, sy = w / REF_W, h / REF_H

    # crop the square first: everything below is in crop space
    x0 = int(round(CROP[0] * w))
    y0 = int(round(CROP[1] * h))
    side = min(int(round(CROP[2] * w)), w - x0, h - y0)
    crop = photo.crop((x0, y0, x0 + side, y0 + side))
    scale = OUT / side  # source px -> output px
    if side != OUT:
        crop = crop.resize((OUT, OUT), Image.LANCZOS)

    rgb = np.asarray(crop, np.float32)

    mask = strap_mask(OUT, (x0, y0), scale, rgb)
    hole = mask > 30
    filled = fill_holes(rgb, hole)
    filled = match_surroundings(filled, rgb, hole)
    filled = add_grain(filled, hole, mask / 255.0)

    # feather the repair into the surrounding shirt
    blend = np.asarray(
        Image.fromarray(mask.astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6)),
        np.float32,
    )[..., None] / 255.0
    rgb = rgb * (1 - blend * 0.92) + filled * (blend * 0.92)

    rgb = cosmic_grade(rgb)
    alpha = elliptical_alpha(OUT)

    subject = np.zeros((OUT, OUT, 4), np.float32)
    subject[..., :3] = rgb
    subject[..., 3] = alpha * 255

    glow = glow_layer(alpha)
    # soften the subject edge itself a touch so it melts into the halo
    subject[..., 3] = np.asarray(
        Image.fromarray(subject[..., 3].astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(1.2)
        ),
        np.float32,
    )

    out = Image.alpha_composite(
        Image.fromarray(glow.astype(np.uint8), "RGBA"),
        Image.fromarray(subject.astype(np.uint8), "RGBA"),
    )
    assets = Path("assets")
    assets.mkdir(parents=True, exist_ok=True)
    out.save(assets / "avatar_clean.png", optimize=True)

    # quick inspection composite on the actual page canvas
    preview = Image.new("RGBA", (OUT, OUT), (9, 7, 20, 255))
    preview.alpha_composite(out)
    preview.convert("RGB").save("/tmp/avatar_preview.png")

    print(f"source {w}x{h} -> crop ({x0},{y0}) side {side} -> {OUT}px")
    print("wrote assets/avatar_clean.png and /tmp/avatar_preview.png")


if __name__ == "__main__":
    main()
