"""Процедурные материалы дерева: террасная доска / термодревесина
(купели, палуба). Текстура детерминирована (seed 20261215).

Вынесено из compiler/emit_gltf.py — модуль зависит только от
numpy/trimesh/PIL и переносим в Pyodide (live-редактор купелей).
"""
import numpy as np

_PLANK_IMG = None
_PLANK_MAT = None


def _plank_image():
    """Текстура одной террасной доски (тайл = доска целиком):
    продольное зерно копчёной термо-древесины с разнотоном вдоль, редкие
    сучки, затемнённые кромки по длинным сторонам. Детерминирована
    (фикс. seed)."""
    global _PLANK_IMG
    if _PLANK_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261215)
        W, H = 512, 64
        base = np.array([88, 58, 34], dtype=float)    # копчёная термо-древесина
        img = np.zeros((H, W, 3), dtype=np.uint8)
        # низкочастотный продольный разнотон: полосы-волокна вдоль доски
        grain = rng.uniform(-1, 1, (H, W // 64))
        grain = np.repeat(grain, 64, axis=1)[:, :W]
        # вторичная волнистость — срез годичных колец
        xx = np.linspace(0, 6 * np.pi, W)[None, :]
        wave = np.sin(xx + rng.uniform(0, 6, (H, 1))) * 6
        tone = base + grain[..., None] * 14 + wave[..., None]
        img[:] = np.clip(tone, 0, 255).astype(np.uint8)
        # сучки: 2-3 тёмных овала с ободом
        for _ in range(rng.randint(2, 4)):
            cx, cy = rng.randint(40, W - 40), rng.randint(10, H - 10)
            ry, rx = np.ogrid[:H, :W]
            r2 = ((rx - cx) / 9.0) ** 2 + ((ry - cy) / 5.0) ** 2
            knot = r2 < 1.0
            rim = (r2 >= 1.0) & (r2 < 2.2)
            img[knot] = np.clip(base * 0.35, 0, 255).astype(np.uint8)
            img[rim] = np.clip(img[rim].astype(float) * 0.72, 0, 255).astype(np.uint8)
        # затемнённые кромки — тень шва между досками
        img[:3] = np.clip(base * 0.5, 0, 255).astype(np.uint8)
        img[-3:] = np.clip(base * 0.5, 0, 255).astype(np.uint8)
        _PLANK_IMG = Image.fromarray(img)
    return _PLANK_IMG


def _plank_material():
    """PBR-материал террасной доски — один инстанс на сцену."""
    global _PLANK_MAT
    if _PLANK_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _PLANK_MAT = PBRMaterial(
            baseColorTexture=_plank_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            metallicFactor=0.0, roughnessFactor=0.8)
    return _PLANK_MAT
