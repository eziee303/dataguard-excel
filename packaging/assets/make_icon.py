"""Build ``DataGuardExcel.ico``, ``DataGuardExcel-256.png``, and tight-cropped web brand PNGs.

    python packaging/assets/make_icon.py

The icons are committed; run this only to regenerate them. The source is the provided
brand logo (``brand-logo.png`` in this folder). Requires Pillow.
Sizes 16-256 px are embedded in the Windows ICO with minimal padding so the emblem
looks crisp, bold, and prominent in the taskbar, desktop shortcut, browser tab, and sidebar.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

SIZES = (16, 24, 32, 48, 64, 128, 256)
PAD_FRAC = 0.03  # minimal margin so the emblem stays bold and prominent


def _content_crop(im: Image.Image) -> Image.Image:
    a = np.asarray(im)
    al = a[..., 3]
    ys, xs = np.nonzero(al > 14)
    if len(xs) == 0:
        return im
    pad = max(2, int((xs.max() - xs.min()) * 0.015))
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(im.width, int(xs.max()) + pad)
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(im.height, int(ys.max()) + pad)
    return im.crop((x0, y0, x1, y1))


def _fitted(size: int, logo: Image.Image, pad_frac: float = PAD_FRAC) -> Image.Image:
    w, h = logo.size
    inner = round(size * (1 - 2 * pad_frac))
    scale = inner / max(w, h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    res = logo.resize((nw, nh), Image.Resampling.LANCZOS)
    if size <= 48:
        res = res.filter(ImageFilter.UnsharpMask(radius=0.6, percent=120, threshold=2))
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(res, ((size - nw) // 2, (size - nh) // 2))
    return canvas


def main() -> None:
    here = Path(__file__).resolve().parent
    repo_root = here.parents[1]
    web_brand = repo_root / "apps" / "web" / "public" / "brand"
    src = here / "brand-logo.png"
    logo = _content_crop(Image.open(src).convert("RGBA"))

    frames = {s: _fitted(s, logo) for s in SIZES}
    order = sorted(SIZES, reverse=True)
    imgs = [frames[s] for s in order]
    imgs[0].save(
        here / "DataGuardExcel.ico",
        format="ICO",
        sizes=[(s, s) for s in order],
        append_images=imgs[1:],
    )
    frames[256].save(here / "DataGuardExcel-256.png")

    if web_brand.is_dir():
        _fitted(512, logo, pad_frac=0.025).save(web_brand / "logo.png", optimize=True)
        _fitted(512, logo, pad_frac=0.025).save(web_brand / "logo-512.png", optimize=True)
        _fitted(192, logo, pad_frac=0.025).save(web_brand / "logo-192.png", optimize=True)
        _fitted(180, logo, pad_frac=0.04).save(web_brand / "apple-touch-icon.png", optimize=True)
        print("updated web brand PNGs in", web_brand)

    print("wrote", here / "DataGuardExcel.ico", "and DataGuardExcel-256.png")


if __name__ == "__main__":
    main()
