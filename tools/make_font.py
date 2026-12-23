"""Oooh Baby yazı tipini imzanın kalem kalınlığına getirir ve web için küçültür.

    .venv-export\\Scripts\\python.exe tools\\make_font.py OoohBaby-Regular.ttf

Tarayıcının `text-stroke` ile kalınlaştırması büyük yazıda harf içinde ince çizgiler bırakıyor;
kalınlık bu yüzden dış çizgilerin kendisine işlenir. fontTools ve brotli gerekir.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
TARGETS = (ROOT / "xyrox_voice" / "web" / "fonts", ROOT / "docs" / "assets" / "fonts")
CHARACTERS = [*range(0x20, 0x7F), *range(0xA0, 0x180), 0x2013, 0x2014,
              *range(0x2018, 0x201F), 0x2022, 0x2026]
GROW = 8.0                  # her yana eklenen kalınlık (1000'lik birimde)


def grow_contour(points: list[tuple[float, float]], amount: float) -> list[tuple[int, int]]:
    """Her noktayı iki komşu kenarının ortak normali yönünde dışarı iter."""
    out = []
    for i, (x, y) in enumerate(points):
        before = next((p for k in range(1, len(points)) if (p := points[i - k]) != (x, y)), None)
        after = next((p for k in range(1, len(points))
                      if (p := points[(i + k) % len(points)]) != (x, y)), None)
        if before is None or after is None:
            out.append((round(x), round(y)))
            continue
        ax, ay = x - before[0], y - before[1]
        bx, by = after[0] - x, after[1] - y
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        # TrueType dış konturu saat yönündedir: dışarısı gidiş yönünün solu.
        nx, ny = -ay / la - by / lb, ax / la + bx / lb
        length = math.hypot(nx, ny)
        if length < 1e-6:
            out.append((round(x), round(y)))
            continue
        reach = amount * min(2.0 / length, 1.6)
        out.append((round(x + nx / length * reach), round(y + ny / length * reach)))
    return out


def main() -> int:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        print("usage: make_font.py OoohBaby-Regular.ttf", file=sys.stderr)
        return 2
    font = TTFont(sys.argv[1])
    options = subset.Options(layout_features=["*"], hinting=False)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=CHARACTERS)
    subsetter.subset(font)
    table = font["glyf"]
    for name in font.getGlyphOrder():
        glyph = table[name]
        if glyph.isComposite() or glyph.numberOfContours < 1:
            continue
        start = 0
        for end in glyph.endPtsOfContours:
            for i, point in enumerate(grow_contour(list(glyph.coordinates[start:end + 1]), GROW)):
                glyph.coordinates[start + i] = point
            start = end + 1
        glyph.recalcBounds(table)
    font.flavor = "woff2"
    for folder in TARGETS:
        font.save(folder / "ooohbaby.woff2")
    return 0


if __name__ == "__main__":
    sys.exit(main())
