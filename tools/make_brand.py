"""assets/signature.png (Xyron'un imzası) -> logo, simge, açılış animasyonunun verisi.

    .venv\\Scripts\\python.exe tools\\make_brand.py

signature.npz: `ink` her pikselin opaklığı, `when` kalemin o piksele değdiği an (0..1).
"""

from __future__ import annotations

import heapq
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SHRINK = 3                  # iz sürme bu kat küçültülmüş görselde yapılır
PEN_LIFT = 90.0             # vuruşlar arasında kalemin havada geçirdiği yol (piksel)

# Kalemin geçtiği noktalar (signature.png pikseli), yazılış sırasıyla.
WORD = [(100, 256), (190, 153), (295, 108), (322, 158), (300, 338), (281, 448), (302, 513),
        (390, 438), (482, 322), (432, 438), (440, 466), (530, 393), (597, 311), (540, 448),
        (442, 698), (332, 808), (317, 748), (412, 578), (542, 453), (650, 358), (716, 306),
        (677, 438), (772, 378), (862, 298), (782, 408), (797, 436), (862, 378), (884, 318),
        (892, 333), (967, 303), (915, 423), (992, 358), (1056, 298), (1015, 398), (1042, 416),
        (1290, 340)]
SLASH = [(632, 47), (300, 338), (26, 690)]
UNDERLINE = [(194, 832), (322, 753), (442, 698), (1296, 500)]


def depth(mask: np.ndarray) -> np.ndarray:
    """Her pikselin kenara uzaklığı (art arda aşındırma)."""
    out, left = np.zeros(mask.shape), mask.copy()
    while left.any():
        out += left
        inner = left.copy()
        inner[1:] &= left[:-1]
        inner[:-1] &= left[1:]
        inner[:, 1:] &= left[:, :-1]
        inner[:, :-1] &= left[:, 1:]
        left = inner
    return out


def walk(mask: np.ndarray, deep: np.ndarray, a: tuple[int, int], b: tuple[int, int]) -> list:
    """Mürekkebin içinden, ortaya yakın kalarak a'dan b'ye en kısa yol."""
    best, came, heap = {a: 0.0}, {}, [(0.0, a)]
    while heap:
        cost, p = heapq.heappop(heap)
        if p == b:
            break
        if cost > best[p]:
            continue
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                q = (p[0] + dy, p[1] + dx)
                if q == p or not (0 <= q[0] < mask.shape[0] and 0 <= q[1] < mask.shape[1]):
                    continue
                if mask[q]:
                    total = cost + np.hypot(dx, dy) * (1 + 6 / deep[q] ** 2)
                    if total < best.get(q, 1e9):
                        best[q], came[q] = total, p
                        heapq.heappush(heap, (total, q))
    path = [b]
    while path[-1] != a:
        path.append(came[path[-1]])
    return path[::-1]


def trace(points: list[tuple[int, int]], mask: np.ndarray, deep: np.ndarray) -> np.ndarray:
    ys, xs = np.nonzero(mask)
    snapped = []
    for x, y in points:
        near = np.argmin((xs - x / SHRINK) ** 2 + (ys - y / SHRINK) ** 2)
        snapped.append((int(ys[near]), int(xs[near])))
    path = [p for a, b in zip(snapped, snapped[1:]) for p in walk(mask, deep, a, b)]
    line = np.array([(x + 0.5, y + 0.5) for y, x in path]) * SHRINK
    kernel = np.ones(5) / 5
    line = straighten(line, np.array([deep[p] for p in path]))
    padded = np.pad(line, ((2, 2), (0, 0)), mode="edge")
    return np.stack([np.convolve(padded[:, i], kernel, "valid") for i in (0, 1)], axis=1)


def straighten(line: np.ndarray, thick: np.ndarray) -> np.ndarray:
    """Kesişimde iz, kalın lekenin ortasına kayar; orada doğru çizgiyle geçilir."""
    usual = np.median(thick)
    out, i = line.copy(), 0
    while i < len(line):
        if thick[i] <= usual * 1.15:
            i += 1
            continue
        j = i
        while j < len(line) and (thick[j:j + 6] > usual * 1.15).any():
            j += 1
        a, b = max(0, i - 6), min(len(line) - 1, j + 5)
        chord = line[a] + (line[b] - line[a]) * np.linspace(0, 1, b - a + 1)[:, None]
        before, after = line[a] - line[max(0, a - 8)], line[min(len(line) - 1, b + 8)] - line[b]
        same_way = before @ after > 0.5 * np.hypot(*before) * np.hypot(*after)
        if same_way and np.abs(chord - line[a:b + 1]).max() < 24:   # dönüşlerin ucu kesilmesin
            out[a:b + 1] = chord
        i = j
    return out


def write_times(ink: np.ndarray, deep: np.ndarray, strokes: list[np.ndarray]) -> np.ndarray:
    when = np.full(ink.shape, np.inf)
    clock, stamps = 0.0, []
    for line in strokes:
        steps = np.hypot(*np.diff(line, axis=0).T)
        at = clock + np.concatenate(([0.0], np.cumsum(steps)))
        stamps += list(zip(line, at))
        clock = at[-1] + PEN_LIFT
    total = stamps[-1][1]
    height, width = ink.shape
    discs = {}
    for r in range(3, 16):
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        discs[r] = yy ** 2 + xx ** 2 <= r ** 2
    # Kesişimde çizgi kalın görünür: yarıçap komşu noktaların ortancası olsun, topak kalmasın.
    raw = np.array([deep[min(int(y / SHRINK), deep.shape[0] - 1),
                         min(int(x / SHRINK), deep.shape[1] - 1)] for (x, y), _at in stamps])
    wide = np.pad(raw, 20, mode="edge")
    radii = np.percentile(np.lib.stride_tricks.sliding_window_view(wide, 41), 40, axis=1)
    for ((x, y), at), radius in zip(stamps, radii):
        reach = int(np.clip(round(radius * SHRINK + 1), 3, 15))
        disc = discs[reach]
        x0, y0 = int(x) - reach, int(y) - reach
        sy = slice(max(0, y0), min(height, y0 + 2 * reach + 1))
        sx = slice(max(0, x0), min(width, x0 + 2 * reach + 1))
        part = disc[sy.start - y0:sy.stop - y0, sx.start - x0:sx.stop - x0]
        area = when[sy, sx]
        area[part & (area > at)] = at
    missing = np.isinf(when) & (ink > 0)
    print(f"ink not reached by the pen: {missing.sum() / (ink > 0).sum():.2%}")
    # Kalemin tam değmediği kenar pikselleri yanındaki en geç çizginin anını alır.
    for _ in range(12):
        near = np.pad(np.where(np.isinf(when), -1.0, when), 1, constant_values=-1.0)
        around = np.maximum.reduce([near[:-2, 1:-1], near[2:, 1:-1], near[1:-1, :-2], near[1:-1, 2:]])
        when = np.where(np.isinf(when) & (around >= 0), around, when)
    when[np.isinf(when)] = total
    return when / total


def draw_icon(lines: list[np.ndarray], size: int, thickness: float) -> Image.Image:
    """Simge: imzadaki X. Küçük boylarda kalem kalınlaşır."""
    big = 1024
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), 190, fill=(0, 0, 0, 255),
                           outline=(70, 70, 70, 255), width=10)
    points = np.concatenate(lines)
    low, high = points.min(axis=0), points.max(axis=0)
    scale = 640 / (high - low).max()
    offset = big / 2 - scale * (low + high) / 2
    for line in lines:
        for x, y in line * scale + offset:
            draw.ellipse((x - thickness, y - thickness, x + thickness, y + thickness), fill="white")
    return image.resize((size, size), Image.LANCZOS)


def main() -> int:
    source = Image.open(ROOT / "assets" / "signature.png").convert("L")
    ink = np.asarray(source)
    small = np.asarray(source.resize((source.width // SHRINK, source.height // SHRINK),
                                     Image.BOX)) > 100
    deep = depth(small)
    word, slash, underline = (trace(p, small, deep) for p in (WORD, SLASH, UNDERLINE))
    when = write_times(ink, deep, [word, slash, underline])
    underline_start = float(when[int(underline[0][1]), int(underline[0][0])])
    np.savez_compressed(ROOT / "assets" / "signature.npz", ink=ink,
                        when=np.round(when * 65535).astype(np.uint16),
                        underline=np.float32(underline_start))

    logo = Image.new("LA", source.size, (255, 0))
    logo.putalpha(source)
    for target in (ROOT / "xyrox_voice" / "web", ROOT / "docs" / "assets"):
        logo.resize((990, 645), Image.LANCZOS).save(target / "signature.png", optimize=True)

    # Kurulum sihirbazı (tkinter) için siyah zeminli küçük boy
    source.resize((168, 109), Image.LANCZOS).save(ROOT / "installer" / "signature.png", optimize=True)

    x_end = int(np.argmin(np.hypot(*(word - np.array([390, 438])).T)[:400]))
    parts = [word[:x_end], slash]
    draw_icon(parts, 512, 24).save(ROOT / "assets" / "icon.png")
    draw_icon(parts, 256, 24).save(ROOT / "docs" / "assets" / "icon.png")
    sizes = (256, 128, 64, 48, 32, 24, 16)
    icons = [draw_icon(parts, s, 24 if s > 64 else 34 if s > 32 else 46) for s in sizes]
    icons[0].save(ROOT / "assets" / "icon.ico", sizes=[(s, s) for s in sizes],
                  append_images=icons[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
