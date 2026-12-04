"""Shrink the architecture PNGs to a small palette. Run after render_arch_full.mjs.

The figures are flat colour plus text, so 64 colours with no dithering is visually the same and about a
quarter of the size. Needs Pillow.

    python3 compress_png.py            # compress ../assets/arch_full*.png in place
"""
from pathlib import Path
from PIL import Image

ASSETS = Path(__file__).resolve().parent.parent / "assets"
COLORS = 64


def main():
    for path in sorted(ASSETS.glob("arch_full*.png")):
        im = Image.open(path).convert("RGB")
        q = im.quantize(colors=COLORS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        before = path.stat().st_size
        q.save(path, optimize=True)
        print(f"{path.name}: {before // 1024} KB -> {path.stat().st_size // 1024} KB, {im.size[0]}x{im.size[1]}")


if __name__ == "__main__":
    main()
