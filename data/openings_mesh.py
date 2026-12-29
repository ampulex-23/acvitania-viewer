"""Оконные и дверные блоки: компаундные меши рама+импосты+стекло
(окна, наружные ПВХ-двери) и глухие внутренние двери — одним мешем
с RGBA-тайлом текстуры (стекло Solar полупрозрачное / чёрный муар
RAL-9005 / металл ручек).

Вынесено из compiler/emit_gltf.py (материалы) и tools/export_building_glb.py
(генераторы) при переструктуризации компилятора — модуль зависит только
от numpy/trimesh/PIL и переносим в Pyodide (браузерный live-редактор
проёмов, viewer/src/liveedit.js).
"""
import math as _m

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

_DOOR_IMG = None
_DOOR_MAT = None
_DOOR_MAT_OPAQUE = None


def _door_image():
    """Текстура компаундной ПВХ-двери (RGBA): верхняя зона — стекло
    Solar тонированное полупрозрачное, нижние полосы — чёрный муар
    RAL-9005 (профили) и матовый металл (ручка). UV снизу вверх:
    металл v~0.05, чёрное v~0.17, стекло v 0.3..1.0. Детерминирована."""
    global _DOOR_IMG
    if _DOOR_IMG is None:
        from PIL import Image
        rng = np.random.RandomState(20261215)
        W, H = 512, 512
        img = np.zeros((H, W, 4), dtype=np.uint8)
        img[..., 3] = 255
        # стекло: дымчато-голубое с лёгким градиентом, alpha ~120
        g1 = int(H * 0.0)
        g2 = int(H * 0.7)
        base = np.array([130, 160, 185], dtype=float)
        grad = np.linspace(-8, 8, g2 - g1)[:, None, None]
        noise = rng.uniform(-3, 3, (g2 - g1, W, 1))
        img[g1:g2, :, :3] = np.clip(base + grad + noise, 0, 255).astype(np.uint8)
        img[g1:g2, :, 3] = 120
        # полоса чёрного муара RAL-9005
        b0, b1 = int(H * 0.78), int(H * 0.88)
        nz = rng.uniform(-4, 4, (b1 - b0, W, 1))
        img[b0:b1, :, :3] = np.clip(np.array([26, 26, 28]) + nz, 0, 255).astype(np.uint8)
        # полоса матового металла
        m0 = int(H * 0.9)
        nz = rng.uniform(-6, 6, (H - m0, W, 1))
        img[m0:, :, :3] = np.clip(np.array([150, 152, 155]) + nz, 0, 255).astype(np.uint8)
        _DOOR_IMG = Image.fromarray(img, "RGBA")
    return _DOOR_IMG


def _door_material():
    global _DOOR_MAT
    if _DOOR_MAT is None:
        from trimesh.visual.material import PBRMaterial
        _DOOR_MAT = PBRMaterial(
            baseColorTexture=_door_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="BLEND",
            metallicFactor=0.0, roughnessFactor=0.55,
            doubleSided=True)
    return _DOOR_MAT


def _door_material_opaque():
    """Непрозрачный вариант дверного материала — для глухих внутренних
    дверей: при BLEND глубина не пишется и дальняя ручка/фурнитура
    просвечивает сквозь створку; стекла тут нет — OPAQUE корректен."""
    global _DOOR_MAT_OPAQUE
    if _DOOR_MAT_OPAQUE is None:
        from trimesh.visual.material import PBRMaterial
        _DOOR_MAT_OPAQUE = PBRMaterial(
            baseColorTexture=_door_image(),
            baseColorFactor=[1.0, 1.0, 1.0, 1.0],
            alphaMode="OPAQUE",
            metallicFactor=0.0, roughnessFactor=0.55,
            doubleSided=True)
    return _DOOR_MAT_OPAQUE


def build_window_mesh(win):
    """Оконный блок одним компаундным мешем: периметральная рама +
    импосты (чёрный муар RAL-9005, 15 мм) и полупрозрачное стекло Solar
    — в одном меш е через RGBA-тайл _door_image (тот же материал, что
    у дверей: чёрный + стекло alpha 120, BLEND). Локальная СК окна:
    x — вдоль ширины, y — нормаль стены, z — вверх; перенос в мир по
    origin/u/n из data/windows_world.json."""
    ft = 0.015          # сечение рамы 15×15 мм
    gt = 0.006          # стекло 6 мм
    w, h = win["w"], win["h"]
    UVB = (0.5, 0.17)   # чёрный муар
    UVG = (0.5, 0.6)    # стекло Solar

    verts, faces, uvs = [], [], []

    def add_box(cx, cz, sx, sz, depth, uv):
        base = len(verts)
        for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                           (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
            verts.append((cx + dx * sx / 2, dy * depth / 2, cz + dz * sz / 2))
            uvs.append(uv)
        f = [(0,3,2),(0,2,1),(4,5,6),(4,6,7),(0,1,5),(0,5,4),
             (2,3,7),(2,7,6),(1,2,6),(1,6,5),(0,4,7),(0,7,3)]
        faces.extend([(a + base, b + base, c + base) for a, b, c in f])

    # рама по периметру
    add_box(w / 2, ft / 2, w, ft, ft, UVB)                  # низ
    add_box(w / 2, h - ft / 2, w, ft, ft, UVB)              # верх
    add_box(ft / 2, h / 2, ft, h - 2 * ft, ft, UVB)         # левая
    add_box(w - ft / 2, h / 2, ft, h - 2 * ft, ft, UVB)     # правая
    for i in range(1, win.get("sections", 1)):              # импосты секций
        x = w * i / win["sections"]
        add_box(x, h / 2, ft, h - 2 * ft, ft, UVB)
    # стекло — единый лист за рамой
    add_box(w / 2, h / 2, w - 2 * ft, h - 2 * ft, gt, UVG)

    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces),
                        process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=np.array(uvs),
                                             material=_door_material())
    o = np.array(win["origin"], dtype=float)
    u = np.array(win["u"], dtype=float)
    n = np.array(win["n"], dtype=float)
    zax = np.array([0.0, 0.0, 1.0])
    T = np.eye(4)
    T[:3, :3] = np.column_stack([u, n, zax])
    T[:3, 3] = o
    m.apply_transform(T)
    return m


def build_door_mesh(door):
    """Компаундная ПВХ-дверь одним мешем: коробка и створки — чёрный
    муар RAL-9005, остекление Solar полупрозрачное (один RGBA-тайл
    текстуры, BLEND). Створки с горизонтальным импостом; активная
    открыта наружу на open_deg, пассивная закрыта; ручка-рычаг
    на активной створке. UV — точечные в цветовые полосы тайла."""
    verts, faces, uvs = [], [], []

    UVB = (0.5, 0.17)   # чёрный муар
    UVM = (0.5, 0.05)   # металл
    UVG = (0.5, 0.6)    # стекло Solar

    def add_raw(pts, uv):
        base = len(verts)
        for p in pts:
            verts.append(p)
            uvs.append(uv)
        f = [(0,3,2),(0,2,1),(4,5,6),(4,6,7),(0,1,5),(0,5,4),
             (2,3,7),(2,7,6),(1,2,6),(1,6,5),(0,4,7),(0,7,3)]
        faces.extend([(a + base, b + base, c + base) for a, b, c in f])

    def box8(cx, cy, cz, hx, hy, hz):
        return [(cx + dx * hx, cy + dy * hy, cz + dz * hz)
                for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                                   (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))]

    def add_box(cx, cy, cz, sx, sy, sz, uv):
        add_raw(box8(cx, cy, cz, sx / 2, sy / 2, sz / 2), uv)

    x = door["x"]
    y0, y1, z0, z1 = door["y0"], door["y1"], door["z0"], door["z1"]
    fw, lt = door["frame_w"], door["leaf_t"]

    # коробка: притолока, порог, стойки — чёрный ПВХ
    fd = 0.07
    add_box(x, (y0 + y1) / 2, z1 - fw / 2, fd, y1 - y0, fw, UVB)
    add_box(x, (y0 + y1) / 2, z0 + 0.0125, fd, y1 - y0, 0.025, UVB)
    add_box(x, y0 + fw / 2, (z0 + z1) / 2, fd, fw, z1 - z0, UVB)
    add_box(x, y1 - fw / 2, (z0 + z1) / 2, fd, fw, z1 - z0, UVB)

    # зона створок: неравные — активная широкая 2/3 с ручкой (южная),
    # пассивная узкая 1/3 на шпингалете (северная)
    yf0, yf1 = y0 + fw + 0.002, y1 - fw - 0.002
    zf0, zf1 = z0 + 0.055, z1 - fw - 0.002
    W = yf1 - yf0
    lw_a = W * 2 / 3     # активная широкая
    lw_p = W / 3         # пассивная узкая
    lh = zf1 - zf0

    PROF = 0.07    # ширина профиля створки
    IMP = 0.05     # импост
    IMP_Z = 0.95   # низ горизонтального импоста от низа створки
    GT = 0.006     # стекло

    def leaf_parts(lw, xform):
        """детали створки ширины lw в локальных координатах
        (ly 0..lw от шарнира, lz 0..lh, lx поперёк толщины)"""
        parts = []
        # стойки створки (у шарнира и свободного края)
        for ly_c in (PROF / 2, lw - PROF / 2):
            pts = []
            for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                               (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
                pts.append(xform(dx * lt / 2,
                                 ly_c + dy * PROF / 2,
                                 lh / 2 + dz * lh / 2))
            parts.append((pts, UVB))
        # верхний и нижний горизонтальные профили
        for lz_c, hh in ((PROF / 2, PROF), (lh - PROF / 2, PROF)):
            pts = []
            for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                               (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
                pts.append(xform(dx * lt / 2,
                                 lw / 2 + dy * (lw - 2 * PROF) / 2,
                                 lz_c + dz * hh / 2))
            parts.append((pts, UVB))
        # горизонтальный импост
        pts = []
        iz = IMP_Z + IMP / 2
        for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                           (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
            pts.append(xform(dx * lt / 2,
                             lw / 2 + dy * (lw - 2 * PROF) / 2,
                             iz + dz * IMP / 2))
        parts.append((pts, UVB))
        # стекла: верхняя и нижняя панели
        for gz0, gz1 in ((PROF, IMP_Z), (IMP_Z + IMP, lh - PROF)):
            pts = []
            gz_c = (gz0 + gz1) / 2
            gh = gz1 - gz0
            for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                               (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)):
                pts.append(xform(dx * GT / 2,
                                 lw / 2 + dy * (lw - 2 * PROF) / 2,
                                 gz_c + dz * gh / 2))
            parts.append((pts, UVG))
        return parts

    # пассивная узкая створка (северная, шпингалет) — закрыта;
    # локальные ly от её южного края, шарнир на северном jamb
    def xform_passive(lx, ly, lz):
        return (x + lx, yf1 - lw_p + ly, zf0 + lz)

    for pts, uv in leaf_parts(lw_p, xform_passive):
        add_raw(pts, uv)

    # активная широкая створка (южная, с ручкой) — шарнир на южном
    # jamb (y=yf0), тело створки в +y; открыта наружу на open_deg
    th = -_m.radians(door["open_deg"]) * door["outward"]
    ct, st = _m.cos(th), _m.sin(th)

    def xform_active(lx, ly, lz):
        rx = lx * ct - ly * st
        ry = lx * st + ly * ct
        return (x + rx, yf0 + ry, zf0 + lz)

    for pts, uv in leaf_parts(lw_a, xform_active):
        add_raw(pts, uv)

    lw = lw_a  # для ручки ниже

    # ручка на активной створке: планка на стойке свободного края,
    # рычаг точно в оси горизонтального импоста (как на реальных
    # остеклённых дверях — средний расклад на высоте ручки)
    imp_c = IMP_Z + IMP / 2          # ось импоста от низа створки
    stile_c = lw - PROF / 2          # ось стойки свободного края
    for sgn in (-1, 1):
        # узкая ответная планка 22×240 мм на стойке створки
        pts = []
        for dx, dy, dz in ((0,-1,-1),(1,-1,-1),(1,1,-1),(0,1,-1),
                           (0,-1,1),(1,-1,1),(1,1,1),(0,1,1)):
            pts.append(xform_active(sgn * (lt / 2 + dx * 0.003),
                                    stile_c + dy * 0.011,
                                    imp_c - 0.045 + dz * 0.12))
        add_raw(pts, UVM)
        # рычаг 110 мм в сторону шарнира по оси импоста, тонкий
        pts = []
        for dx, dy, dz in ((0,0,-1),(1,0,-1),(1,1,-1),(0,1,-1),
                           (0,0,1),(1,0,1),(1,1,1),(0,1,1)):
            pts.append(xform_active(sgn * (lt / 2 + 0.003 + dx * 0.014),
                                    stile_c - 0.011 - dy * 0.11,
                                    imp_c + dz * 0.009))
        add_raw(pts, UVM)

    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces),
                        process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=np.array(uvs),
                                             material=_door_material())
    return m


def build_interior_door_mesh(door):
    """Внутренняя одностворчатая дверь ДВ1/ДВ2 одним мешем: коробка и
    глухая створка (сэндвич-панель) — чёрный муар RAL-9005, горизонтальный
    импост-расклад на створке, ручка-рычаг с двух сторон. Створка открыта
    в мокрое помещение (на север) на open_deg. Та же RGBA-текстура, что
    у наружных дверей; UV точечные. Стены x-направленные (y=const)."""
    verts, faces, uvs = [], [], []

    UVB = (0.5, 0.17)   # чёрный муар
    UVM = (0.5, 0.05)   # металл

    def add_raw(pts, uv):
        base = len(verts)
        for p in pts:
            verts.append(p)
            uvs.append(uv)
        f = [(0,3,2),(0,2,1),(4,5,6),(4,6,7),(0,1,5),(0,5,4),
             (2,3,7),(2,7,6),(1,2,6),(1,6,5),(0,4,7),(0,7,3)]
        faces.extend([(a + base, b + base, c + base) for a, b, c in f])

    def add_box(cx, cy, cz, sx, sy, sz, uv):
        pts = [(cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2)
               for dx, dy, dz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                                  (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))]
        add_raw(pts, uv)

    y = door["y"]
    x0, x1, z0, z1 = door["x0"], door["x1"], door["z0"], door["z1"]
    fw, lt = door["frame_w"], door["leaf_t"]

    # коробка: притолока + стойки (порога нет — внутренняя дверь)
    fd = 0.07
    add_box((x0 + x1) / 2, y, z1 - fw / 2, x1 - x0, fd, fw, UVB)
    add_box(x0 + fw / 2, y, (z0 + z1) / 2, fw, fd, z1 - z0, UVB)
    add_box(x1 - fw / 2, y, (z0 + z1) / 2, fw, fd, z1 - z0, UVB)

    # зона створки
    xf0, xf1 = x0 + fw + 0.002, x1 - fw - 0.002
    zf0, zf1 = z0 + 0.005, z1 - fw - 0.002
    lw = xf1 - xf0
    lh = zf1 - zf0

    IMP = 0.05
    IMP_Z = 0.95    # низ импоста-расклада от низа створки
    s = +1.0 if door["hinge"] == "west" else -1.0
    hx = xf0 if door["hinge"] == "west" else xf1
    th = _m.radians(door["open_deg"]) * s * door["swing"]
    ct, st = _m.cos(th), _m.sin(th)

    def xform(lx, ly, lz):
        # закрытое положение отн. шарнира: вдоль стены s·ly, нормаль lx
        dx, dy = s * ly, lx
        rx = dx * ct - dy * st
        ry = dx * st + dy * ct
        return (hx + rx, y + ry, zf0 + lz)

    # створка — глухая сэндвич-панель: сплошной бокс
    pts = []
    for dx, dy, dz in ((-1,0,0),(1,0,0),(1,1,0),(-1,1,0),
                       (-1,0,1),(1,0,1),(1,1,1),(-1,1,1)):
        pts.append(xform(dx * lt / 2, dy * lw, dz * lh))
    add_raw(pts, UVB)

    # горизонтальный импост-расклад: тонкое ребро на обеих гранях
    for sgn in (-1, 1):
        pts = []
        for dx, dy, dz in ((0,-1,-1),(1,-1,-1),(1,1,-1),(0,1,-1),
                           (0,-1,1),(1,-1,1),(1,1,1),(0,1,1)):
            pts.append(xform(sgn * (lt / 2 + dx * 0.004),
                             lw / 2 + dy * (lw - 0.02) / 2,
                             IMP_Z + IMP / 2 + dz * IMP / 2))
        add_raw(pts, UVB)

    # ручка: планка на свободном крае створки в оси импоста + рычаги
    imp_c = IMP_Z + IMP / 2
    stile_c = lw - 0.035
    for sgn in (-1, 1):
        pts = []
        for dx, dy, dz in ((0,-1,-1),(1,-1,-1),(1,1,-1),(0,1,-1),
                           (0,-1,1),(1,-1,1),(1,1,1),(0,1,1)):
            pts.append(xform(sgn * (lt / 2 + dx * 0.003),
                             stile_c + dy * 0.011,
                             imp_c - 0.045 + dz * 0.12))
        add_raw(pts, UVM)
        pts = []
        for dx, dy, dz in ((0,0,-1),(1,0,-1),(1,1,-1),(0,1,-1),
                           (0,0,1),(1,0,1),(1,1,1),(0,1,1)):
            pts.append(xform(sgn * (lt / 2 + 0.003 + dx * 0.014),
                             stile_c - 0.011 - dy * 0.11,
                             imp_c + dz * 0.009))
        add_raw(pts, UVM)

    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces),
                        process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=np.array(uvs),
                                             material=_door_material())
    return m
