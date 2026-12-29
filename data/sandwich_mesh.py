"""Сэндвич-стек стен: меши слоёв панели, материалы/текстуры пирога,
канонические составы LAYERS/ZONES по ТЗ (docs/22, канон docs/23).

Вынесено из tools/export_building_glb.py + compiler/emit_gltf.py в рамках
переструктуризации компилятора в модули с чистыми зависимостями — модуль
использует только numpy/trimesh/shapely/PIL и потому переносим в Pyodide
(браузерный live-компилятор, см. poc/pyodide-compiler).

compiler/emit_gltf.py ре-экспортирует материалы для обратной
совместимости существующих импортов.
"""
import math

import numpy as np
import trimesh

FRAME_DEPTH = 0.089      # каркас C89


LAYERS = {
    "membrane_t": 0.001,
    "vapor_t": 0.001,
    # шляпный профиль ЛСТК 20×60 (ТЗ): высота сечения 20 мм — вентзазор,
    # спинка 60 мм, полная ширина с полками ~90 мм; силуэт трапецией
    "hat_d": 0.02,       # глубина вентзазора фасада и сервисного зазора
    "hat_back": 0.06,    # спинка
    "hat_full": 0.09,    # с полками
    "sub_pitch": 0.4,    # шаг внутренней подсистемы (ТЗ)
    # steam: деревянный брусок 20×40 плашмя — глубина 20, ширина 40 вдоль u
    "batten_d": 0.02,
    "batten_w": 0.04,
    "rib_h": 0.021,      # высота трапеции С21
    "rib_pitch": 0.1,    # шаг волн вдоль u
}


ZONES = {
    "dry":   {"wool": 0.100, "vapor": "sizh", "sub": "hat",    "finish_t": 0.025},
    "wet":   {"wool": 0.150, "vapor": "sizh", "sub": "hat",    "finish_t": 0.037},
    "steam": {"wool": 0.150, "vapor": "foil", "sub": "batten", "finish_t": 0.014},
}



_SANDWICH_IMG = None


_SANDWICH_MAT = None


# UV-полосы атласа сэндвича (v-координаты центров полос)
SW_UV = {
    "vapor": 0.05,       # СИЖ пароизоляция — бледно-синяя плёнка
    "foil": 0.14,        # фольга парных — серебристая
    "insulation": 0.28,  # минвата — жёлто-оранжевая волокнистая
    "membrane": 0.41,    # СДМ ветрозащита — тёмно-серая плёнка
    "hatsteel": 0.53,    # шляпный профиль ЛСТК — оцинковка светлая
    "hatsub": 0.53,      # внутренняя подсистема — тот же профиль/тексель
    "batten": 0.65,      # брусок парных — дерево
    "profilist": 0.76,   # профлист чёрный RAL9005
    "gklv": 0.86,        # ГКЛВ — бледно-кремовый гипсокартон
    "tile": 0.93,        # керамогранит мокрых зон — светлый холодный
    "wagonka": 0.985,    # вагонка парных — светлое дерево
}


def _sandwich_image():
    """Текстура-атлас слоёв сэндвича стены (RGBA, все полосы непрозрачны):
    точечные UV, как у дверей. Детерминирована."""
    global _SANDWICH_IMG
    if _SANDWICH_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261217)
        W, H = 512, 512
        img = np.zeros((H, W, 4), dtype=np.uint8)
        img[..., 3] = 255

        def band(v0, v1, base, noise=4, fibrous=False):
            # UV v=0 в glTF — низ текстуры: строки массива зеркальны v
            y0, y1 = H - int(H * v1), H - int(H * v0)
            nz = rng.uniform(-noise, noise, (y1 - y0, W, 1))
            tone = np.array(base, dtype=float) + nz
            if fibrous:
                # горизонтальные волокна ваты — полосы-разнотон вдоль x
                fib = np.sin(np.linspace(0, 40 * np.pi, W)[None, :]
                             + rng.uniform(0, 6, (y1 - y0, 1))) * 7
                tone = tone + fib[..., None]
            img[y0:y1, :, :3] = np.clip(tone, 0, 255).astype(np.uint8)

        band(0.0, 0.09, [170, 195, 215], 5)          # vapor СИЖ бледно-синий
        band(0.09, 0.19, [200, 205, 212], 3)         # foil серебристый
        band(0.19, 0.36, [222, 166, 62], 10, True)   # минвата жёлтая волокнистая
        band(0.36, 0.46, [70, 72, 76], 4)            # membrane СДМ тёмная
        band(0.46, 0.60, [176, 184, 192], 5)         # hatsteel оцинковка
        band(0.60, 0.71, [154, 108, 62], 9)          # batten дерево
        band(0.71, 0.81, [26, 26, 28], 2)            # профлист чёрный RAL9005
        band(0.81, 0.90, [228, 222, 205], 3)         # ГКЛВ кремовый
        band(0.90, 0.96, [188, 200, 208], 3)         # керамогранит светло-серый
        band(0.96, 1.0, [216, 186, 138], 5, True)    # вагонка липа/осина, волокна
        # швы досок: вагонка горизонтальная, повтор полосы = высота бэнда;
        # тёмная линия шва у нижнего края повтора, светлая фаска выше
        y0, y1 = H - int(H * 1.0), H - int(H * 0.96)
        rows = y1 - y0
        gap = max(1, int(rows * 0.22))      # теневой шов ~20% доски
        seam = np.array([128, 92, 52])
        img[y1 - gap:y1, :, :3] = seam      # v=0.96 — низ бэнда, верх строк
        hl = max(1, int(rows * 0.08))
        img[y0:y0 + hl, :, :3] = np.array([238, 214, 168])  # фаска-бисквит
        _SANDWICH_IMG = Image.fromarray(img, "RGBA")
    return _SANDWICH_IMG


_WAGONKA_IMG = None


_WAGONKA_MAT = None


def _wagonka_image():
    """Текстура вагонки парной: один тайл = одна доска штиль 96 мм.
    repeat-развёртка (glTF wrap по умолчанию): UV v = z/0.096 без модуля.
    Шов — теневая линия у низа доски, фаска-бисквит выше, волокна вдоль
    доски (горизонтальные разнотон-полосы). Детерминирована."""
    global _WAGONKA_IMG
    if _WAGONKA_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261219)
        W, H = 512, 256          # H = одна доска 96 мм
        img = np.zeros((H, W, 4), dtype=np.uint8)
        img[..., 3] = 255
        base = np.array([216, 186, 138], dtype=float)   # липа/осина
        # волокна вдоль доски: разнотон-полосы вдоль x, плюс точечный шум
        nz = rng.uniform(-4, 4, (H, W, 1))
        fib = np.sin(np.linspace(0, 26 * np.pi, W)[None, :]
                     + rng.uniform(0, 6, (H, 1))) * 4
        tone = base + nz + fib[..., None]
        # лёгкий разнотон «сердцевина/заболонь» медленной волной по высоте
        slow = np.sin(np.linspace(0, 2.2 * np.pi, H))[:, None, None] * 3
        tone = tone + slow
        img[..., :3] = np.clip(tone, 0, 255).astype(np.uint8)
        # UV v=0 — низ текстуры, строки зеркальны: низ доски = нижние строки
        # теневой шов внизу доски (4 мм ≈ 4% высоты) с мягкой тенью выше
        seam_rows = int(H * 0.045)
        for i in range(seam_rows):
            k = 1.0 - 0.55 * (1 - i / seam_rows) ** 2     # темнее к низу
            row = H - 1 - i                                # нижние строки = v≈0
            img[row, :, :3] = (img[row, :, :3] * k * 0.55).astype(np.uint8)
        # фаска-бисквит — светлая линия сразу над швом
        hl0 = H - 1 - seam_rows - 3
        img[hl0:hl0 + 2, :, :3] = np.array([240, 216, 170])
        _WAGONKA_IMG = Image.fromarray(img, "RGBA")
    return _WAGONKA_IMG


def _wagonka_material():
    global _WAGONKA_MAT
    if _WAGONKA_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _WAGONKA_MAT = PBRMaterial(
            baseColorTexture=_wagonka_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="OPAQUE",
            metallicFactor=0.0, roughnessFactor=0.8,
            doubleSided=True)
    return _WAGONKA_MAT


_STONE_IMG = None


_STONE_MAT = None


def _stone_image():
    """Текстура фальш-панели «плитняк» по референсу White Hills:
    прямоугольные камни грубого скола — кромки волнистые рваные (не
    полигональные), внутри камня сильный мелко- и среднемасштабный
    рельеф с пятнами-выщерблинами, притенение у кромок — объём.
    Тайл 1.28×0.64 м, швы непрерывны при повторе по x. Детерминирована."""
    global _STONE_IMG
    if _STONE_IMG is None:
        from PIL import Image, ImageDraw
        rng = np.random.RandomState(20261226)
        W, H = 512, 256            # тайл 1.28×0.64 м → 400 px/м
        img = np.zeros((H, W, 4), dtype=np.uint8)
        img[..., 3] = 255
        img[..., :3] = np.array([62, 58, 54])      # шов глубокий тёмный

        def smooth_noise(shape, rng, amp):
            """среднемасштабные пятна: мелкий массив → билинейное растяжение"""
            small = rng.uniform(-amp, amp, (max(2, shape[0] // 9),
                                            max(2, shape[1] // 9)))
            up = np.array(Image.fromarray(
                ((small - small.min()) / max(1e-9, np.ptp(small)) * 255
                 ).astype(np.uint8)).resize((shape[1], shape[0]),
                                            Image.BILINEAR), dtype=float)
            return (up / 255.0) * (small.max() - small.min()) + small.min()

        rows = 4
        rh_px = H // rows
        for r in range(rows):
            y0 = r * rh_px
            # раскладка строго периодична по ширине тайла: сумма камней и
            # швов ряда масштабируется точно в W — иначе на стыке тайла
            # образовывалась широкая чёрная щель (разрыв раскладки)
            widths = []
            total = 0.0
            while total < W:
                w0 = rng.uniform(70, 170)
                g0 = rng.uniform(2, 4)
                widths.append((w0, g0))
                total += w0 + g0
            kk = W / total
            widths = [(w0 * kk, g0 * kk) for w0, g0 in widths]
            rot = int(rng.uniform(0, len(widths)))
            widths = widths[rot:] + widths[:rot]
            x = 0.0
            for wstone, gap in widths:
                hh = int(round(rh_px - gap))
                # волнистый контур: вершины по периметру прямоугольника
                # с мелким рваным джиттером перпендикулярно кромке
                def wavy_edge(xa, ya, xb, yb, amp, n, av=None):
                    # av — джиттер вдоль нормали кромки: у вертикальных
                    # кромок меньше, иначе вертикальный шов скачет шириной
                    if av is None:
                        av = amp
                    pts = []
                    for k in range(n + 1):
                        t = k / n
                        px = xa + (xb - xa) * t
                        py = ya + (yb - ya) * t
                        if 0 < k < n:
                            vert = abs(yb - ya) > abs(xb - xa)
                            px += rng.uniform(-av if vert else -amp,
                                              av if vert else amp)
                            py += rng.uniform(-amp if vert else -av,
                                              amp if vert else av)
                        pts.append((px, py))
                    return pts
                a = 2.2
                av = 0.9
                pts = (wavy_edge(0, 0, wstone, 0, a, 7, av)
                       + wavy_edge(wstone, 0, wstone, hh, a, 4, av)[1:]
                       + wavy_edge(wstone, hh, 0, hh, a, 7, av)[1:]
                       + wavy_edge(0, hh, 0, 0, a, 4, av)[1:-1])
                tone0 = rng.uniform(158, 196)
                warm = rng.uniform(-4, 16)
                base = np.array([tone0 + warm, tone0 + warm * 0.4,
                                 tone0 - warm * 0.5])
                for xa in (x, x - W, x + W):
                    x0, x1 = max(0, xa), min(W, xa + wstone)
                    if x1 - x0 < 4:
                        continue
                    ys = int(round(y0 + gap / 2))
                    sw = int(round(x1 - x0))
                    mask = Image.new("L", (int(sw) + 8, int(hh) + 8), 0)
                    dr = ImageDraw.Draw(mask)
                    dr.polygon([(px - (x0 - xa) + 4, py + 4) for px, py in pts],
                               fill=255)
                    mm = np.array(mask) > 0
                    shp = mm.shape
                    # рельеф скола: средние пятна ±16 + мелкое зерно ±6 +
                    # несколько выщерблин — тёмных округлых провалов
                    tex = smooth_noise(shp, rng, 16) \
                          + rng.uniform(-6, 6, shp)
                    for _ in range(int(rng.uniform(2, 5))):
                        cy, cx2 = rng.uniform(0, shp[0]), rng.uniform(0, shp[1])
                        rr = rng.uniform(4, 12)
                        yy, xx = np.mgrid[0:shp[0], 0:shp[1]]
                        tex = tex - np.exp(-((yy - cy) ** 2
                                             + (xx - cx2) ** 2) / (2 * rr ** 2)) \
                              * rng.uniform(14, 30)
                    stone = np.clip(base + tex[..., None], 0, 255)
                    # притенение у кромки: эрозия маски — кольцо 2–3 px
                    from PIL import ImageFilter
                    erm = np.array(mask.filter(
                        ImageFilter.MinFilter(5))) > 0
                    ring = mm & ~erm
                    # клип границ тайла
                    sx0, sy0 = int(x0) - 4, ys - 4
                    tx0, ty0 = max(0, sx0), max(0, sy0)
                    tx1 = min(W, sx0 + shp[1])
                    ty1 = min(H, sy0 + shp[0])
                    if tx1 - tx0 < 2 or ty1 - ty0 < 2:
                        continue
                    qx0, qy0 = tx0 - sx0, ty0 - sy0
                    qx1, qy1 = qx0 + (tx1 - tx0), qy0 + (ty1 - ty0)
                    mmc = mm[qy0:qy1, qx0:qx1]
                    scc = stone[qy0:qy1, qx0:qx1]
                    sub = img[ty0:ty1, tx0:tx1, :3].astype(float)
                    img[ty0:ty1, tx0:tx1, :3] = np.where(
                        mmc[..., None], scc.astype(float), sub).astype(np.uint8)
                    # кольцо притенения у кромки — объёмный скол
                    ringc = ring[qy0:qy1, qx0:qx1]
                    sub2 = img[ty0:ty1, tx0:tx1, :3].astype(float)
                    img[ty0:ty1, tx0:tx1, :3] = np.where(
                        ringc[..., None], sub2 * 0.72, sub2).astype(np.uint8)
                x += wstone + gap
        _STONE_IMG = Image.fromarray(img, "RGBA")
    return _STONE_IMG


_PLANKWOOD_IMG = None


_PLANKWOOD_MAT = None


def _plankwood_image():
    """Текстура фальш-панели «мостовая» — пластик под дерево, горизонтальные
    доски: тёплый коричневый разнотон, волокна вдоль доски, тёмный шов-
    кромка снизу каждой доски и редкие вертикальные стыки вразбежку.
    Тайл 1.2×0.9 м (6 досок по 150 мм); волокна синтезированы суммой
    синусоид с целыми волновыми числами — непрерывны при повторе по x.
    Детерминирована."""
    global _PLANKWOOD_IMG
    if _PLANKWOOD_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261229)
        W, H = 480, 360            # тайл 1.2×0.9 м → 400 px/м
        img = np.zeros((H, W, 3), dtype=float)
        nb, bh = 6, H // 6
        xs = np.arange(W)
        for r in range(nb):
            y0 = r * bh
            # базовый тон доски: тёплый средне-коричневый с разнотоном рядов
            tt = rng.uniform(0.9, 1.12)
            base = np.array([138.0, 92.0, 55.0]) * tt
            # волокна: сумма синусоид вдоль x (целые k — периодичность
            # гарантирована), амплитуда/фаза свои на каждую строку пикселей,
            # плюс медленная модуляция тона по длине доски
            grain = np.zeros((bh, W))
            for _k, amp in ((2, 5.0), (3, 3.5), (5, 2.5), (8, 2.0), (13, 1.5)):
                ph = rng.uniform(0, 2 * np.pi)
                a = amp * rng.uniform(0.7, 1.3)
                row = a * np.sin(2 * np.pi * _k * xs / W + ph)
                grain += row[None, :] * rng.uniform(0.75, 1.25, (bh, 1))
            # длинные медленные полосы-волокна: модуляция по y внутри доски
            fib = rng.uniform(-1, 1, (bh, 1)) * 4.0
            grain += fib
            seg = base[None, None, :] + grain[:, :, None]
            # мелкое зерно
            seg += rng.uniform(-2.5, 2.5, (bh, W, 1))
            img[y0:y0 + bh] = seg
            # вертикальные стыки коротких досок вразбежку: 1–2 на ряд,
            # рисуются с учётом врапа (x-W) — непрерывны на стыке тайла
            for jx in rng.uniform(0, W, size=rng.randint(1, 3)):
                jxi = int(jx)
                for dx in (jxi, jxi - W):
                    if 0 <= dx < W - 1:
                        img[y0:y0 + bh, dx:dx + 1] *= 0.62
                        img[y0:y0 + bh, dx + 1:dx + 2] *= 0.78
        # шов-кромка снизу доски: 2 px тень + 1 px блик сверху следующей
        for r in range(nb):
            yb0 = (r + 1) * bh - 2
            img[yb0:yb0 + 2] *= 0.55
            yt = r * bh
            img[yt:yt + 1] *= 1.18
        img = np.clip(img, 0, 255).astype(np.uint8)
        out = np.dstack([img, np.full((H, W), 255, dtype=np.uint8)])
        _PLANKWOOD_IMG = Image.fromarray(out, "RGBA")
    return _PLANKWOOD_IMG


def _plankwood_material():
    global _PLANKWOOD_MAT
    if _PLANKWOOD_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _PLANKWOOD_MAT = PBRMaterial(
            baseColorTexture=_plankwood_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="OPAQUE",
            metallicFactor=0.0, roughnessFactor=0.8,
            doubleSided=True)
    return _PLANKWOOD_MAT


def _stone_material():
    global _STONE_MAT
    if _STONE_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _STONE_MAT = PBRMaterial(
            baseColorTexture=_stone_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="OPAQUE",
            metallicFactor=0.0, roughnessFactor=0.95,
            doubleSided=True)
    return _STONE_MAT


def _sandwich_material():
    global _SANDWICH_MAT
    if _SANDWICH_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _SANDWICH_MAT = PBRMaterial(
            baseColorTexture=_sandwich_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="OPAQUE",
            metallicFactor=0.0, roughnessFactor=0.75,
            doubleSided=True)
    return _SANDWICH_MAT


_TILE_IMG = None


_TILE_MAT = None


def _tile_image():
    """Тайл керамики мокрых зон: бассейновая квадратная плитка 100×100 мм —
    белая глазурь с лёгким голубым отливом, как в бассейнах. Разнотон
    плиток от белого к светло-аква, перепады тона мягкие, шов светлый.
    Тайл 1.2×0.9 м = 12×9 плиток, периодичен по построению. Детерминирован."""
    global _TILE_IMG
    if _TILE_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261231)
        W, H = 480, 360            # тайл 1.2×0.9 м → 400 px/м
        tw = 40                    # плитка 100×100 мм в px
        g = 2                      # шов 5 мм в px
        img = np.zeros((H, W, 3), dtype=float)
        img[:] = np.array([176.0, 186, 190])       # шов светлый серо-голубой

        rows, cols = H // tw, W // tw
        for r in range(rows):
            for c in range(cols):
                x0, y0 = c * tw + g, r * tw + g
                x1, y1 = (c + 1) * tw - g, (r + 1) * tw - g
                w2, h2 = x1 - x0, y1 - y0
                # разнотон: белый ↔ светло-аква, плавный перепад
                blueness = rng.uniform(0.0, 1.0) ** 1.5   # больше белых
                base = np.array([
                    245 - 34 * blueness,      # R 245→211
                    248 - 12 * blueness,      # G 248→236
                    250 - 4 * blueness,       # B 250→246
                ]) * rng.uniform(0.97, 1.02)
                tile = np.broadcast_to(base[None, None, :],
                                       (h2, w2, 3)).copy()
                # мягкие облака глазури ±4
                small = rng.uniform(-1, 1, (4, 4))
                up = np.array(Image.fromarray(
                    ((small - small.min())
                     / max(1e-9, np.ptp(small)) * 255).astype(np.uint8)
                ).resize((w2, h2), Image.BILINEAR), dtype=float)
                up = up / 255.0 * 8 - 4
                tile += up[:, :, None]
                tile += rng.uniform(-1.5, 1.5, (h2, w2, 1))
                img[y0:y1, x0:x1] = tile
                # глазурная фаска: блик верхней кромки, лёгкая тень нижней
                img[y0:y0 + 1, x0:x1] *= 1.05
                img[y1 - 1:y1, x0:x1] *= 0.94

        img = np.clip(img, 0, 255).astype(np.uint8)
        out = np.dstack([img, np.full((H, W), 255, dtype=np.uint8)])
        _TILE_IMG = Image.fromarray(out, "RGBA")
    return _TILE_IMG


def _tile_material():
    global _TILE_MAT
    if _TILE_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _TILE_MAT = PBRMaterial(
            baseColorTexture=_tile_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            metallicFactor=0.0, roughnessFactor=0.35)   # глазурь
    return _TILE_MAT



def layout_lattice(ku0, ku1, z0, ztmin, openings, stud_us, kw,
                   vstep=0.6, hstep=0.6):
    """Конструктивная раскладка контробрешётки из шляпного профиля.

    Рецепт (СП 522.1325800.2023 + практика ЛСТК, исследование дек 2026):
    профлист вертикальный → несущий слой — ГОРИЗОНТАЛЬНЫЕ прогоны, на них
    лист и саморезы; вертикали — контррейки вентзазора/выравнивания, и они
    ОБЯЗАНЫ попадать в стойки каркаса C89: саморезу нужна сталь, крепление
    сквозь мембрану в «воздух» недопустимо.

    Вертикали: станции стоек — единственные точки крепления. Кластеры ближе
    60 мм (сдвоенные/угловые) — одна станция; прореживание до разделения
    400 мм — контррейка на каждой стойке кластера не нужна, листу хватает
    опоры ≤600. У проёмов — обечайки на стойках вне проёма; края extent —
    опора кромки листа; провисы >600 закрываются вставками на стойках.

    Горизонтали: ОБЯЗАТЕЛЬНЫЕ линии — низ стены, верх стены, под каждым
    подоконником и над каждым проёмом (вне z-полосы проёма → непрерывны,
    опора кромок листа); между ними промежуточные ряды равным шагом ≤600.

    Возвращает (vpos, rows): центры вертикальных треков и z-центры
    горизонтальных рядов. Обрезка по проёмам/наклонному верху — на эмиттере.
    """
    VSTEP = vstep
    GAPU = 0.02    # зазор кромки проёма → грань вертикальной обечайки
    GAPZ = 0.015   # зазор кромки проёма → грань горизонтального ряда
    MINSEG = 0.15  # сегменты короче не генерируются
    MINSEP = 0.40  # минимальное разделение рядовых вертикалей
    studs = sorted(stud_us or [])

    def in_opening_u(p, expand=0.0):
        return any(op["u0"] - expand < p < op["u1"] + expand
                   for op in openings)

    ust = []
    for s in studs:
        if ku0 - 0.1 <= s <= ku1 + 0.1 and (not ust or s - ust[-1] > 0.06):
            ust.append(s)

    vprio = {}   # центр → приоритет (1 = край/обечайка, 0 = рядовой)

    def vput(p, prio):
        if not (ku0 + kw / 2 - 0.005 <= p <= ku1 - kw / 2 + 0.005):
            return
        p = round(p, 4)
        vprio[p] = max(vprio.get(p, 0), prio)

    def snap_stud(p):
        if not ust:
            return p
        return min(ust, key=lambda s: abs(s - p))

    if ust:
        # прореживание станций — точное ДП вместо жадного покрытия: стоимость
        # разрыва 0 при 350–600 мм, мала при 250–350/600–620, велика при
        # сгустке <250 и провисе >620; +1 за каждую вертикаль. ДП находит
        # глобально лучший набор — кластеры сдвоенных/угловых стоек
        # схлопываются без образования провисов, а там, где каркас сам
        # редкий (cripple-зоны), сохраняется максимально ровный шаг
        def gapcost(g):
            # плавная стоимость: идеал 350–600 мм — 0; сгустки растут к 100 мм,
            # провисы растут плавно — обрыв на жёстком пороге делал цепочку
            # через стойки с шагом 630 дороже одного провиса в 2 метра
            if g > 0.6:
                return (g - 0.6) * 30.0
            if g < 0.35:
                return (0.35 - g) * 40.0
            return 0.0

        n = len(ust)
        INF = float("inf")
        dp = [INF] * n
        par = [-1] * n
        dp[0] = 1.0
        for j in range(1, n):
            for i in range(j):
                if dp[i] == INF:
                    continue
                c = dp[i] + gapcost(ust[j] - ust[i]) + 1.0
                if c < dp[j]:
                    dp[j] = c
                    par[j] = i
        kept = []
        k = n - 1
        while k >= 0:
            kept.append(ust[k])
            k = par[k]
        for s in sorted(kept):
            vput(s, 0)
    else:
        # нет данных о стойках — честный регулярный ряд от края
        p = ku0 + 0.05 + kw / 2
        while p + kw / 2 < ku1 + 0.01:
            vput(p, 0)
            p += VSTEP
    # края extent — опора кромки листа
    vput(snap_stud(ku0 + 0.05 + kw / 2), 1)
    vput(snap_stud(ku1 - 0.05 - kw / 2), 1)
    # обечайки проёмов: идеальная позиция — грань профиля в 20 мм от кромки;
    # снап на ближайшую стойку ВНЕ проёма в пределах 300 мм — иначе идеальная
    for op in openings:
        for pe in (op["u0"] - GAPU - kw / 2, op["u1"] + GAPU + kw / 2):
            cand = [s for s in ust if abs(s - pe) <= 0.3
                    and not in_opening_u(s, kw / 2 - 0.005)]
            sp = min(cand, key=lambda s: abs(s - pe)) if cand else pe
            vput(sp, 1)

    # дедупликация ближе 150 мм: выживает высший приоритет (обечайка
    # вытесняет рядовую вертикаль — она и есть опора кромки проёма)
    vpos = []
    for p in sorted(vprio):
        if vpos and p - vpos[-1] < MINSEG:
            if vprio[p] > vprio.get(vpos[-1], 0):
                vpos[-1] = p
            continue
        vpos.append(p)
    # большие разрывы (>700 — возникают редко, при коллизиях дедупликации
    # у проёмов) закрываем стойкой строго внутри разрыва с отступом 150 от
    # концов. Разрывы 600–700 у кромок проёмов оставляем: там лист держат
    # непрерывные подоконная/надпроёмная горизонтали, а плотные пары
    # вертикалей конструктивно бессмысленны
    for _pass in range(12):
        adds = []
        for a, b in zip(vpos, vpos[1:]):
            if b - a > VSTEP + 0.1:
                lo, hi = a + MINSEG, b - MINSEG
                cand = [s for s in ust if lo < s < hi and s not in vpos]
                if cand:
                    mid = (a + b) / 2
                    adds.append(min(cand, key=lambda s: abs(s - mid)))
        if not adds:
            break
        vpos = sorted(vpos + adds)

    # ----- горизонтали: обязательные линии + равномерные промежуточные -----
    mandatory = set()
    mandatory.add(round(z0 + 0.10 + kw / 2, 4))           # низ стены
    mandatory.add(round(ztmin - 0.05 - kw / 2, 4))        # верх стены
    for op in openings:
        if op["z0"] > z0 + 0.3:   # окно — подоконная линия (у двери её нет)
            mandatory.add(round(op["z0"] - GAPZ - kw / 2, 4))
        mandatory.add(round(op["z1"] + GAPZ + kw / 2, 4))  # надпроёмная

    def fill_rows(a, b):
        """Промежуточные центры рядов между опорными линиями a и b —
        интервал делится на равные пролёты ≤ hstep."""
        gap = b - a
        if gap <= hstep + 1e-9:
            return []
        n = math.ceil(gap / hstep)
        step = gap / n
        return [round(a + step * (i + 1), 4) for i in range(n - 1)]

    chain = [z0] + sorted(mandatory) + [ztmin]
    rows = sorted(mandatory)
    for a, b in zip(chain, chain[1:]):
        for cz in fill_rows(a, b):
            # не лепим ряд вплотную к обязательной линии (<150 мм)
            if all(abs(cz - m) >= MINSEG for m in rows):
                rows.append(cz)
    rows.sort()
    return vpos, rows


def build_sandwich_layers(panel, layers, frame_depth, zcl, zones_spec=None,
                          stud_us=None):
    """Меши слоёв сэндвича одной панели — по ноде на слой (дерево вьюера
    раскрывает пирог в подгруппах). Generic: панель задаётся осью в плане
    (anchor/u/out), проёмами и наклонным верхом zt0/zt1. Всё строится
    в локальной СК (u вдоль стены, w наружу, z вверх) и переносится в мир
    одной матрицей. Плитные слои — extrude_polygon с отверстиями проёмов;
    профлист — гофрированные патчи вокруг проёмов, верх по наклону."""
    import math
    from shapely.geometry import Polygon
    from trimesh.creation import extrude_polygon

    L = panel["len"]
    z0 = panel["z0"]
    zt0, zt1 = panel["zt0"], panel["zt1"]
    openings = panel.get("openings", [])

    def ztop(u):
        return zt0 + (zt1 - zt0) * u / L

    # мировая матрица: local (u, w, z) → world (x, y, z)
    ax, ay = panel["anchor"]
    ux, uy = panel["u"]
    ox, oy = panel["out"]
    W = np.array([
        [ux, ox, 0.0, ax],
        [uy, oy, 0.0, ay],
        [0.0, 0.0, 1.0, zcl],
        [0.0, 0.0, 0.0, 1.0],
    ])

    buckets = {}

    def use(key):
        if key not in buckets:
            buckets[key] = {"verts": [], "faces": [], "uvs": []}
        return buckets[key]

    def finish():
        out = {}
        for key, bk in buckets.items():
            if not bk["faces"]:
                continue
            m = trimesh.Trimesh(vertices=np.array(bk["verts"]),
                                faces=np.array(bk["faces"]), process=False)
            if key == "wagonka":
                mat = _wagonka_material()
            elif key == "falshstone":
                mat = _stone_material()
            elif key == "plankwood":
                mat = _plankwood_material()
            elif key == "tile":
                mat = _tile_material()
            else:
                mat = _sandwich_material()
            m.visual = trimesh.visual.TextureVisuals(
                uv=np.array(bk["uvs"]), material=mat)
            m.apply_transform(W)
            out[key] = m
        return out

    vt = layers["vapor_t"]
    mt = layers["membrane_t"]
    hat_d = layers["hat_d"]      # шляпный профиль 20×60 — вентзазор 20 мм
    hat_b = layers["hat_back"]
    hat_f = layers["hat_full"]
    sub_pitch = layers["sub_pitch"]
    bat_d = layers["batten_d"]
    bat_w = layers["batten_w"]
    rh = layers["rib_h"]
    pitch = layers["rib_pitch"]
    hd = frame_depth / 2
    if zones_spec is None:
        zones_spec = {"dry": {"wool": frame_depth - 0.002, "vapor": "sizh",
                              "sub": "hat", "finish_t": 0.025}}

    def add_box(key, cu, cw, cz, su, sw, sz):
        b = use(key)
        base = len(b["verts"])
        uv = (0.5, SW_UV[key])
        for du, dw, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                           (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
            b["verts"].append((cu + du * su / 2, cw + dw * sw / 2, cz + dz * sz / 2))
            b["uvs"].append(uv)
        f = [(0,3,2),(0,2,1),(4,5,6),(4,6,7),(0,1,5),(0,5,4),
             (2,3,7),(2,7,6),(1,2,6),(1,6,5),(0,4,7),(0,7,3)]
        b["faces"].extend([(a + base, b2 + base, c + base) for a, b2, c in f])

    def add_hat(key, cu, w_base, w_crown, z1, z2):
        """Силуэт шляпного профиля ЛСТК: трапецеидальное сечение — полная
        ширина с полками на плоскости w_base, спинка на w_crown; вытяжка
        по z. Полый тонкостенный профиль упрощён до сплошного силуэта —
        на масштабе здания стенка 0.5–1 мм не читается."""
        b = use(key)
        base = len(b["verts"])
        uv = (0.5, SW_UV[key])
        hb, hf = hat_b / 2, hat_f / 2
        for z in (z1, z2):
            for du, w in ((-hf, w_base), (hf, w_base),
                          (hb, w_crown), (-hb, w_crown)):
                b["verts"].append((cu + du, w, z))
                b["uvs"].append(uv)
        # нижняя и верхняя крышки + 4 грани сечения
        f = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
             (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2),
             (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)]
        b["faces"].extend([(a + base, b2 + base, c + base) for a, b2, c in f])

    def add_hat_h(key, cz, w_base, w_crown, u1, u2):
        """Горизонтальный шляпный профиль: то же сечение, что add_hat,
        но повернутое — ширина профиля вертикальна (в z), вытяжка вдоль u.
        Порядок углов сечения тот же: полки на w_base (±hf), спинка
        на w_crown (±hb)."""
        b = use(key)
        base = len(b["verts"])
        uv = (0.5, SW_UV[key])
        hb, hf = hat_b / 2, hat_f / 2
        for u in (u1, u2):
            for dz, w in ((-hf, w_base), (hf, w_base),
                          (hb, w_crown), (-hb, w_crown)):
                b["verts"].append((u, w, cz + dz))
                b["uvs"].append(uv)
        f = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
             (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2),
             (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)]
        b["faces"].extend([(a + base, b2 + base, c + base) for a, b2, c in f])


    # ---------- плитные слои: полигон в (u,z) с отверстиями проёмов ----------
    # угловые стыки: зоны срезов по концам — наружная (профлист), середина
    # пирога, внутренняя обшивка; junctions[end] = {outer, mid, inner}
    jn = panel.get("junctions", {})

    # экстерьерный сегмент: стена может быть наружной лишь на части длины;
    # угловые поправки переопределяют пределы там, где есть стык
    ext = panel.get("extent") or [0.0, L]

    def ulim(zone):
        u_lo, u_hi = ext[0], ext[1]
        if "start" in jn and zone in jn["start"]:
            u_lo = jn["start"][zone]
        if "end" in jn and zone in jn["end"]:
            u_hi = jn["end"][zone]
        return u_lo, u_hi

    def ztop_in(ua, ub):
        # верх полигона под наклон внутри диапазона
        return [(ua, ztop(ua)), (ub, ztop(ub))]

    def make_poly_span(ua, ub):
        # булева разность всех проёмов: корректна и для окон внутри,
        # и для дверей, касающихся низа, и для проёмов, частично
        # перекрытых границей сегмента (зонирование пирога)
        from shapely.geometry import box as shp_box
        outline = [(ua, z0), (ub, z0)] + [(ub, ztop(ub)), (ua, ztop(ua))]
        base = Polygon(outline)
        for op in openings:
            base = base.difference(
                shp_box(op["u0"], op["z0"], op["u1"], op["z1"]))
        if base.is_empty:
            return []
        if base.geom_type == "Polygon":
            return [base]
        if base.geom_type == "MultiPolygon":
            return list(base.geoms)
        raise ValueError(f"полигон стены распался: {base.geom_type}")

    def make_poly(zone):
        ua, ub = ulim(zone)
        return make_poly_span(ua, ub)

    poly_mid = make_poly("mid")

    def add_slab(key, wc, t, polys=None):
        # extrude_polygon: полигон в XY, вытяжка вдоль Z на t.
        # remap в локальную СК: x_l = x_e, y_l(w) = z_e - t/2 + wc, z_l = y_e
        b = use(key)
        # falshstone в атласе нет — у него своя текстура и repeat-UV ниже
        uv = (0.5, SW_UV.get(key, 0.76))
        A = np.array([
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, wc - t / 2],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ])
        # вагонка читается как доски: v циклится по высоте доски 96 мм
        # (шов внизу полосы бэнда), u вдоль стены — волокна текстуры
        WAGONKA_PITCH = 0.096
        for poly in (polys if polys is not None else poly_mid):
            m = extrude_polygon(poly, t)
            m.apply_transform(A)
            base = len(b["verts"])
            for v in m.vertices:
                b["verts"].append(tuple(v))
                if key == "wagonka":
                    # repeat-текстура: тайл = доска 96 мм, без модуля
                    b["uvs"].append((v[0] / 1.7, v[2] / WAGONKA_PITCH))
                elif key == "falshstone":
                    # тайл камня 1.28×0.64 м, repeat без модуля
                    b["uvs"].append((v[0] / 1.28, v[2] / 0.64))
                elif key == "tile":
                    # тайл керамогранита 1.2×0.9 м, repeat без модуля
                    b["uvs"].append((v[0] / 1.2, v[2] / 0.9))
                else:
                    b["uvs"].append(uv)
            for f in m.faces:
                b["faces"].append((int(f[0]) + base, int(f[1]) + base, int(f[2]) + base))

    # наружная общая часть пирога — одинакова для всех зон (ТЗ)
    add_slab("membrane", hd + mt / 2, mt, make_poly("membrane"))

    # зонированная внутренняя часть: сегменты по типу помещения за стеной.
    # вата заподлицо с наружной гранью каркаса, протрузия внутрь честно по
    # толщине ТЗ; пароизоляция/фольга — по внутренней грани ваты; далее
    # сервисный зазор (шляпный/брусок) и отделка
    i_lo, i_hi = ulim("inner")
    f_lo, f_hi = ulim("frame")
    FIN_KEY = {"dry": "gklv", "wet": "tile", "steam": "wagonka"}

    def ztop_seg(u):
        return ztop(u)

    for seg in panel.get("zones") or [{"u0": 0.0, "u1": L, "zone": "dry"}]:
        zspec = zones_spec.get(seg["zone"], zones_spec["dry"])
        sa = max(seg["u0"], i_lo)
        sb = min(seg["u1"], i_hi)
        # вата лежит в толще каркаса и обрезается с ним (зона frame),
        # пароизоляция/подсистема/отделка — внутренние слои (зона inner)
        fa = max(seg["u0"], f_lo)
        fb = min(seg["u1"], f_hi)
        if fb - fa >= 0.02:
            poly_frame = make_poly_span(fa, fb)
        else:
            poly_frame = []
        if sb - sa < 0.02:
            continue
        poly_seg = make_poly_span(sa, sb)
        # вата сжата в толще каркаса (решение заказчика): геометрическая
        # толщина = глубина каркаса, не номинал зоны. Иначе вата 100–150
        # протрудирует за внутреннюю грань C89 на 11–62 мм и подсистема с
        # отделкой плавает на мягком слое вместо крепления к стойкам.
        # Все последующие слои считаются от среза ваты — при wool_t =
        # каркасу они ложатся ровно на грань каркаса: пароизоляция по
        # стойкам, брусок/шляпник крепятся в каркас. Номинал ТЗ (100/150)
        # остаётся в zones_spec для спецификации/сметы
        wool_t = frame_depth - 0.002
        # вата: наружная грань у наружной грани каркаса (внутри мембраны)
        w_wool = hd - 0.001 - wool_t / 2
        if poly_frame:
            add_slab("insulation", w_wool, wool_t, poly_frame)
        # пароизоляция по внутренней грани ваты
        w_vap = hd - 0.001 - wool_t - vt / 2
        add_slab("foil" if zspec["vapor"] == "foil" else "vapor",
                 w_vap, vt, poly_seg)
        # сервисный/вент зазор: шляпный профиль шаг 400 или брусок (парные)
        w_in = w_vap - vt / 2
        is_hat = zspec["sub"] == "hat"
        sub_d = hat_d if is_hat else bat_d
        sub_w = hat_f if is_hat else bat_w
        sub_key = "hatsub" if is_hat else "batten"
        w_sub_in = w_in              # плоскость полок (у пароизоляции)
        sta = []
        t = math.ceil(sa / sub_pitch) * sub_pitch
        while t < sb:
            sta.append(t)
            t += sub_pitch
        for us in sta:
            zt = ztop(us)
            segs = [[z0, zt]]
            for op in openings:
                if us + sub_w / 2 > op["u0"] and us - sub_w / 2 < op["u1"]:
                    nxt = []
                    for a, bb in segs:
                        if bb <= op["z0"] or a >= op["z1"]:
                            nxt.append([a, bb])
                        else:
                            if a < op["z0"]:
                                nxt.append([a, op["z0"]])
                            if bb > op["z1"]:
                                nxt.append([op["z1"], bb])
                    segs = nxt
            for a, bb in segs:
                if bb - a < 0.02:
                    continue
                if is_hat:
                    add_hat(sub_key, us, w_sub_in, w_sub_in - sub_d, a, bb)
                else:
                    add_box(sub_key, us, w_sub_in - sub_d / 2, (a + bb) / 2,
                            sub_w, sub_d, bb - a)
        # отделка — на спинках/брусках подсистемы
        fin_t = zspec["finish_t"]
        w_fin = w_in - sub_d - fin_t / 2
        add_slab(FIN_KEY[seg["zone"]], w_fin, fin_t, poly_seg)

    # ---------- контробрешётка: конструктивная раскладка шляпного профиля ----------
    # раскладка — чистая функция layout_lattice (см. выше): вертикали на
    # стойках каркаса, обечайки проёмов, обязательные линии горизонталей.
    # Здесь — только эмиссия: обрезка вертикалей по проёмам/наклонному верху,
    # обрезка горизонталей с отбросом сегментов короче 150 мм
    ku0, ku1 = ulim("lattice")
    kw = hat_f
    MINSEG = 0.15
    ztmin = min(ztop(ku0 + 0.01), ztop(ku1 - 0.01))
    vpos, rows = layout_lattice(ku0, ku1, z0, ztmin, openings, stud_us, kw)
    # станции зажимаются в пределы реза с учётом полуширины рейки: на
    # угловых стыках пределы — согласованные плоскости развязки, рейка не
    # может протрудировать за них в тело смежной стены
    if ku1 - ku0 >= kw:
        vpos = sorted({round(min(max(us, ku0 + kw / 2), ku1 - kw / 2), 5)
                       for us in vpos})
    else:
        vpos = []

    for us in vpos:
        zt = ztop(us)
        segs = [[z0, zt]]
        for op in openings:
            if us + kw / 2 > op["u0"] and us - kw / 2 < op["u1"]:
                nxt = []
                for a, bb in segs:
                    if bb <= op["z0"] or a >= op["z1"]:
                        nxt.append([a, bb])
                    else:
                        if a < op["z0"]:
                            nxt.append([a, op["z0"]])
                        if bb > op["z1"]:
                            nxt.append([op["z1"], bb])
                segs = nxt
        for a, bb in segs:
            if bb - a < 0.04:
                continue
            # шляпный профиль: полки на мембране, спинка наружу
            add_hat("hatsteel", us, hd + mt, hd + mt + hat_d, a, bb)

    # горизонтальные ряды из layout_lattice: обрезка по проёмам и наклонному
    # верху, сегменты короче 150 мм не генерируются
    for cz in rows:
        if cz > ztop(ku0 + 0.01) and cz > ztop(ku1 - 0.01):
            continue
        segs = [[ku0, ku1]]
        for op in openings:
            if cz + kw / 2 > op["z0"] and cz - kw / 2 < op["z1"]:
                nxt = []
                for a, bb in segs:
                    if bb <= op["u0"] or a >= op["u1"]:
                        nxt.append([a, bb])
                    else:
                        if a < op["u0"]:
                            nxt.append([a, op["u0"]])
                        if bb > op["u1"]:
                            nxt.append([op["u1"], bb])
                segs = nxt
        for a, bb in segs:
            # края, вышедшие за наклонный верх, подрезаем по станциям
            while bb - a > 0.02 and ztop(a + 0.01) < cz:
                a += 0.01
            while bb - a > 0.02 and ztop(bb - 0.01) < cz:
                bb -= 0.01
            if bb - a < MINSEG:
                continue
            add_hat_h("hatsteel", cz, hd + mt + hat_d, hd + mt + 2 * hat_d,
                      a, bb)

    # ---------- профлист С21: гофрированные патчи вокруг проёмов ----------
    yb = hd + mt + 2 * hat_d + 0.0015
    # С21-1000 ГОСТ 24045: шаг 100 мм, прогиб 35 / скат 15 / гребень 35 / скат 15
    wave = [(0.0, 0.0), (0.035, 0.0), (0.05, rh), (0.085, rh), (0.10, 0.0)]
    phase0 = -0.0012   # ход волны начинается чуть раньше края панели

    def wave_depth(u):
        ph = (u - phase0) % pitch
        for (xa, ya), (xb, yb2) in zip(wave, wave[1:]):
            if xa <= ph <= xb:
                return ya + (yb2 - ya) * (ph - xa) / (xb - xa)
        return 0.0

    def columns(ua, ub):
        cols = [(ua, wave_depth(ua))]
        t = phase0 + math.floor((ua - phase0) / pitch) * pitch
        while t < ub:
            for fx, fy in wave[1:]:
                xx = t + fx
                if ua + 1e-9 < xx < ub - 1e-9:
                    cols.append((xx, fy))
            t += pitch
        cols.append((ub, wave_depth(ub)))
        # dedupe почти совпадающих
        out = [cols[0]]
        for c in cols[1:]:
            if c[0] - out[-1][0] > 1e-6:
                out.append(c)
            else:
                out[-1] = c
        return out

    def corr_patch(ua, ub, zlo, zhi_fn):
        cols = columns(ua, ub)
        if len(cols) < 2:
            return
        b = use("profilist")
        verts, faces, uvs = b["verts"], b["faces"], b["uvs"]
        base = len(verts)
        uv = (0.5, SW_UV["profilist"])
        ncol = 0
        for cu, dep in cols:
            zh = zhi_fn(cu)
            if zh - zlo < 0.005:
                # колонна вырождена (наклонный верх ушёл ниже zlo) — заглушка
                zh = zlo + 0.005
            verts.append((cu, yb + dep, zlo))
            uvs.append(uv)
            verts.append((cu, yb + dep, zh))
            uvs.append(uv)
            ncol += 1
        for i in range(ncol - 1):
            a = base + i * 2
            faces.append((a, a + 2, a + 3))
            faces.append((a, a + 3, a + 1))
            # обратная сторона — рёбра читаются и изнутри
            faces.append((a, a + 3, a + 2))
            faces.append((a, a + 1, a + 3))

    # фальш-панель «плитняк» ниже окон: профлист обрезан по нижней грани
    # окон, нижняя полоса стены — каменная панель (задаётся ключом stone
    # в данных панели: вводная заказчика — южные стены под окнами).
    # stone.z1 — верх полосы; stone.z0 — необязательный низ: без него
    # полоса идёт от юбки основания (−0.35, закрывает обвязку), с ним —
    # парящая бандажная полоса, а профлист заполняет и под камнем
    stone_spec = panel.get("stone") or {}
    stone_z1 = stone_spec.get("z1")
    Z_SKIRT = -0.35
    stone_z0 = stone_spec.get("z0")
    sz0_eff = stone_z0 if stone_z0 is not None else Z_SKIRT
    # разбиение u-оси кромками проёмов; диапазон — наружная зона (углы)
    ou0, ou1 = ulim("outer")
    edges = sorted({ou0, ou1}
                   | {op["u0"] for op in openings}
                   | {op["u1"] for op in openings})
    for i in range(len(edges) - 1):
        ua, ub = edges[i], edges[i + 1]
        if ub - ua < 1e-6:
            continue
        um = (ua + ub) / 2
        op = next((o for o in openings
                   if o["u0"] - 1e-9 < um < o["u1"] + 1e-9), None)
        # ход волны шире панели на 1.2 мм по концам: стык соседних внапуск
        pa = ua - 0.0012 if ua == ou0 else ua
        pb = ub + 0.0012 if ub == ou1 else ub
        # блокирующие интервалы по z в этой u-колонне: каменная полоса
        # и проём; профлист покрывает комплемент — куски между ними и
        # до наклонного верха. Пересекающиеся блоки сливаем (окно,
        # зашедшее в камень, не даёт двойного покрытия)
        blocks = []
        if stone_z1 and stone_z1 - sz0_eff > 0.02:
            blocks.append([sz0_eff, stone_z1])
        if op is not None:
            blocks.append([op["z0"], op["z1"]])
        blocks.sort()
        merged = []
        for a0, b0 in blocks:
            if merged and a0 <= merged[-1][1] + 1e-9:
                merged[-1][1] = max(merged[-1][1], b0)
            else:
                merged.append([a0, b0])
        cov = []
        cur = z0
        for a0, b0 in merged:
            if a0 > cur:
                cov.append((cur, a0))
            cur = max(cur, b0)
        cov.append((cur, None))  # верхний кусок — до ztop(u)
        for zlo, zhi in cov:
            if zhi is not None:
                # промежуточный кусок: тоньше 5 мм не генерируем
                if zhi - zlo > 0.005:
                    corr_patch(pa, pb, zlo, lambda u, zz=zhi: zz)
            else:
                # верхний кусок: при plank надпроёмную зону закрывает
                # мостовая панель — профлист там не нужен
                if panel.get("plank") and op is not None \
                        and zlo >= op["z1"] - 1e-9:
                    continue
                corr_patch(pa, pb, zlo, ztop)

    # ---------- фальш-панель «мостовая» над окнами --------------------
    # трапециевидная вставка от верха проёма до наклонного верха стены:
    # тонкий лист (толщина как у профлиста — нулевая, двусторонний),
    # плоскость чуть горячее впадин гофры, но глубже гребней — читается
    # как утопленная в раму панель, как на референсе заказчика
    if panel.get("plank"):
        w_plank = yb + 0.012
        for op in openings:
            ua, ub, zb = op["u0"], op["u1"], op["z1"]
            za, zbb = ztop(ua), ztop(ub)
            if min(za, zbb) - zb < 0.02:
                continue
            b = use("plankwood")
            base = len(b["verts"])
            for cu, cz in ((ua, zb), (ub, zb), (ub, zbb), (ua, za)):
                b["verts"].append((cu, w_plank, cz))
                # тайл 1.2×0.9 м, repeat без модуля — доски горизонтальны
                b["uvs"].append((cu / 1.2, cz / 0.9))
            b["faces"].append((base, base + 1, base + 2))
            b["faces"].append((base, base + 2, base + 3))
            b["faces"].append((base, base + 2, base + 1))
            b["faces"].append((base, base + 3, base + 2))

    # ---------- фальш-панель плитняка: полоса от низа стены до низа окон ----------
    # толщина 40 мм (фактурная 3–5 см по вводной), лицо чуть горячее
    # гребней гофры — читается как массивный каменный цокольный бэнда
    if stone_z1 and stone_z1 - sz0_eff > 0.02:
        from shapely.geometry import box as shp_box, Polygon as ShpPoly2
        # юбка опускается до низа основания: обвязка 100×100 заканчивается
        # на мировой z 0.16 (замер по grillage_beam) — камень закрывает край
        # пирога пола и фермы сплошной линией цоколя. Координаты панели
        # локальные: мир = локаль + clearance 0.5, поэтому низ юбки тут
        # −0.35 → мировой 0.15, перекрытие 10 мм ниже обвязки. Явный
        # stone.z0 поднимает низ полосы — парящий бандаж без юбки
        band = ShpPoly2([(ou0, sz0_eff), (ou1, sz0_eff), (ou1, stone_z1), (ou0, stone_z1)])
        for op in openings:
            # проёмы вырезаются ровно по контуру: подоконный отлив теперь
            # без рогов, ровно по ширине проёма — зубья целые, торец полки
            # стыкуется в грань зуба встык
            band = band.difference(
                shp_box(op["u0"], op["z0"], op["u1"], op["z1"]))
        if not band.is_empty:
            polys = [band] if band.geom_type == "Polygon" else list(band.geoms)
            # задняя грань панели — на спинках горизонтальных треков решётки
            # (yb - 0.0015) с зазором 1 мм: панель крепится НА решётку, а не
            # проглатывает её (коллизия 13.5 мм); лицо выходит за гребни гофры
            STONE_T = 0.04
            w_rear = yb - 0.0015 + 0.001
            add_slab("falshstone", w_rear + STONE_T / 2, STONE_T, polys)

    # ---------- металлические откосы проёмов (смета: 47.8 м.п.) ----------
    # облицовка туннеля проёма: полосы от плоскости профлиста вглубь
    # до внутренней финишной плоскости зоны за проёмом. Нулевая толщина,
    # двусторонние — листовое гнутое изделие, как угловые планки
    def add_quad(key, pts, uv_key="profilist"):
        b = use(key)
        base = len(b["verts"])
        uv = (0.5, SW_UV[uv_key])
        for p in pts:
            b["verts"].append(p)
            b["uvs"].append(uv)
        b["faces"].append((base, base + 1, base + 2))
        b["faces"].append((base, base + 2, base + 3))
        b["faces"].append((base, base + 2, base + 1))
        b["faces"].append((base, base + 3, base + 2))

    def finish_depth_at(um):
        # внутренняя финишная плоскость (отрицательный w) зоны в точке u
        zn = "dry"
        for seg in panel.get("zones") or []:
            if seg["u0"] - 1e-9 <= um <= seg["u1"] + 1e-9:
                zn = seg["zone"]
                break
        zs = zones_spec.get(zn, zones_spec["dry"])
        sub_d2 = hat_d if zs["sub"] == "hat" else bat_d
        # финишная внутренняя плоскость — в w отрицательна (внутрь от оси);
        # вата сжата в толще каркаса — глубина от грани каркаса, не от номинала
        wool_g = frame_depth - 0.002
        return hd - 0.001 - wool_g - vt - sub_d2 - zs["finish_t"]

    w_out = yb            # плоскость основания профлиста
    # полосы смещены внутрь проёма на 2.5 мм — металл облицовывает срез
    # пирога внапуск, иначе coplanar-полоса и торец ваты z-fight'ятся
    INSET = 0.0025
    for op in openings:
        um = (op["u0"] + op["u1"]) / 2
        w_in = finish_depth_at(um)
        ou0, ou1, oz0, oz1 = op["u0"], op["u1"], op["z0"], op["z1"]
        # вертикальные откосы (u-грани): полоса в плоскости (w,z)
        for uu, sg in ((ou0, 1.0), (ou1, -1.0)):
            uu += sg * INSET
            add_quad("otkos", [(uu, w_out, oz0), (uu, w_out, oz1),
                               (uu, w_in, oz1), (uu, w_in, oz0)])
        # верхний откос (z-грань): полоса в плоскости (u,w)
        add_quad("otkos", [(ou0, w_out, oz1 - INSET), (ou1, w_out, oz1 - INSET),
                           (ou1, w_in, oz1 - INSET), (ou0, w_in, oz1 - INSET)])
        # нижний (подоконный) — только если проём не доходит до низа стены
        if oz0 > z0 + 0.005:
            add_quad("otkos", [(ou1, w_out, oz0 + INSET), (ou0, w_out, oz0 + INSET),
                               (ou0, w_in, oz0 + INSET), (ou1, w_in, oz0 + INSET)])
            # подоконный отлив снаружи (тот же гнутый лист, что цокольный):
            # полка с уклоном наружу ~15°, кромка-капельник отогнута вниз;
            # рога по 30 мм за грани проёма. Без него вода с окна стекает
            # по пирогу. На стенах с каменным бэндом камень поднят ровно до
            # подоконника — отлив не может стартовать от плоскости профлиста
            # (прошёл бы сквозь тело камня): полка садится поверх верхней
            # кромки камня, выходя из-под рамы у самого лица бэнда
            stone_here = stone_z1 and stone_z1 >= oz0 - 0.01
            w_face = (yb + 0.0395) if stone_here else (w_out - 0.005)
            # полка ровно по ширине проёма (−1 мм на кромку): рога за грани
            # проёма несовместимы с глубокой полкой — они проходили бы сквозь
            # пирог и зубья камня. Торец полки стыкуется в грань зуба встык,
            # как в реальном узле с подрезкой планки по простенкам
            wA, wB = ou0 + 0.001, ou1 - 0.001
            # полка идёт ИЗ-ПОД РАМЫ через весь туннель наружу: рама стоит
            # на оси стены (w≈0), отлив не может начинаться у лица камня —
            # иначе висит в воздухе, а в разрыве видна контробрешётка.
            # Задняя кромка утоплена в нижнюю раму на пару мм (крепление в
            # подставочный профиль), далее полка с пологим уклоном проходит
            # над подоконным откосом и выходит наружу
            profw = [
                (0.0, oz0 + 0.012),                # задняя кромка — в раме окна
                (w_face, oz0 + 0.006),             # у лица камня/стены
                (w_face + 0.055, oz0 - 0.035),     # наружная кромка (уклон)
                (w_face + 0.055, oz0 - 0.062),     # капельник вниз
            ]
            for (w1c, z1c), (w2c, z2c) in zip(profw, profw[1:]):
                add_quad("otlivwin", [(wA, w1c, z1c), (wB, w1c, z1c),
                                      (wB, w2c, z2c), (wA, w2c, z2c)])

    # ---------- цокольный узел (Узел 3 ТЗ) ----------
    # Отлив VikingMP E — гнутый лист по низу фасада: вертикальная нога
    # уходит за профлист, полка выходит за гребни гофры с уклоном наружу,
    # кромка-капельник отогнута вниз. Приток вентзазора — открытая щель
    # между низом профлиста и полкой отлива; в щели — просечно-вытяжная
    # сетка ячейкой ≤5×5 против грызунов (лента в плоскости вентзазора)
    cu0, cu1 = ulim("outer")
    # для стен с каменной юбкой опорный узел — внизу юбки (юбка закрывает
    # старую отметку z0): нога уходит за камень, полка проходит лицо камня;
    # приток вентзазора и сетка — там же, иначе зазор за юбкой глухой
    z_ob = z0
    w_shelf = yb + rh + 0.045
    if stone_z1 and stone_z0 is None:
        # камень в режиме юбки — закрывает низ стены до основания:
        # цокольный отлив идёт по низу юбки, полка за лицо камня.
        # Парящая полоса (явный stone.z0) низа стены не касается —
        # цоколь остаётся штатным, у низа профлиста
        z_ob = sz0_eff       # низ юбки (локаль; мир = +0.5)
        w_shelf = yb + 0.0395 + 0.045   # лицо камня + полка 45 мм
    prof = [
        (yb - 0.004, z_ob + 0.08),       # верх вертикальной ноги (за листом)
        (yb - 0.004, z_ob - 0.012),      # низ ноги — перегиб в полку
        (w_shelf, z_ob - 0.026),         # наружная кромка полки (уклон ~10°)
        (w_shelf, z_ob - 0.048),         # капельник вниз
    ]
    # дверные проёмы доходят до низа стены — там нет ни пирога, ни вентщели:
    # отлив и сетка идут только по стеновым участкам, иначе лента отлива
    # висит фантомной перекладиной поперёк прохода на террасу
    doorfree = [[cu0, cu1]]
    for op in openings:
        if not op.get("door"):
            continue
        nxt = []
        for a, bb in doorfree:
            if bb <= op["u0"] or a >= op["u1"]:
                nxt.append([a, bb])
            else:
                if a < op["u0"]:
                    nxt.append([a, op["u0"]])
                if bb > op["u1"]:
                    nxt.append([op["u1"], bb])
        doorfree = nxt
    for a, bb in doorfree:
        if bb - a < 0.01:
            continue
        for (w1, z1c), (w2, z2c) in zip(prof, prof[1:]):
            add_quad("otliv", [(a, w1, z1c), (bb, w1, z1c),
                               (bb, w2, z2c), (a, w2, z2c)])
        w_mesh = hd + mt + hat_d / 2
        add_quad("setka", [(a, w_mesh, z_ob - 0.005), (bb, w_mesh, z_ob - 0.005),
                           (bb, w_mesh, z_ob + 0.045), (a, w_mesh, z_ob + 0.045)],
                 uv_key="membrane")

    return finish()
