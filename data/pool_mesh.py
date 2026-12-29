"""Меши купели-бочки: вертикальные шпонки термодерева, нержавеющие
обручи, борт-кольцо, внутреннее сиденье и подножки, внешняя лесенка,
зеркало воды. Локальная СК: центр чаши в (0,0), z=0 — НИЗ чаши
(опора на фермы пола). UV — цилиндрические, текстура доски из
compiler.emit_gltf. Все размеры в метрах, детерминировано.
"""
import math

import numpy as np
import trimesh


def _ring_cylinder(r_out, z0, z1, n, r_in=None, cap_bottom=False):
    """Цилиндрическая стенка (или кольцо, если r_in) с UV: u — по
    окружности в метрах, v — по высоте. Возвращает (verts, faces, uvs)."""
    verts, faces, uvs = [], [], []

    def add_ring(r, z):
        row = []
        for i in range(n + 1):
            th = 2 * math.pi * i / n
            row.append(len(verts))
            verts.append((r * math.cos(th), r * math.sin(th), z))
            # волокно шпонки вертикально: u — высота, v — окружность
            uvs.append((z * 2.0, th * r))
        return row

    out_lo = add_ring(r_out, z0)
    out_hi = add_ring(r_out, z1)
    for i in range(n):
        faces.append((out_lo[i], out_lo[i + 1], out_hi[i + 1]))
        faces.append((out_lo[i], out_hi[i + 1], out_hi[i]))
    rings = [(out_lo, out_hi)]
    if r_in:
        in_lo = add_ring(r_in, z0)
        in_hi = add_ring(r_in, z1)
        for i in range(n):  # внутренняя стенка — нормали внутрь
            faces.append((in_lo[i + 1], in_lo[i], in_hi[i]))
            faces.append((in_lo[i + 1], in_hi[i], in_hi[i + 1]))
        # верхняя и нижняя горизонтальные кромки кольца
        for i in range(n):
            # верх
            faces.append((out_hi[i], out_hi[i + 1], in_hi[i + 1]))
            faces.append((out_hi[i], in_hi[i + 1], in_hi[i]))
            # низ
            faces.append((out_lo[i + 1], out_lo[i], in_lo[i]))
            faces.append((out_lo[i + 1], in_lo[i], in_lo[i + 1]))
    if cap_bottom:
        # дно — диск на z0
        cen = len(verts)
        verts.append((0.0, 0.0, z0))
        uvs.append((0.0, 0.0))
        row = add_ring(r_out, z0)  # uv радиальные — приблизительно
        for i in range(n):
            faces.append((cen, row[i], row[i + 1]))
    return verts, faces, uvs


def _disc(r, z, n=48, drop=0.0):
    verts = [(0.0, 0.0, z)]
    uvs = [(0.5, 0.5)]
    faces = []
    for i in range(n + 1):
        th = 2 * math.pi * i / n
        verts.append((r * math.cos(th), r * math.sin(th), z))
        uvs.append((0.5 + 0.5 * math.cos(th), 0.5 + 0.5 * math.sin(th)))
    for i in range(n):
        faces.append((0, i + 1, i + 2))
    return verts, faces, uvs


def _ring_cylinder_span(r_out, z0, z1, a0, a1, n, r_in):
    """Кольцевой сегмент (a0..a1) стенки толщиной r_in..r_out с торцевыми
    крышками — для сиденья с проёмом входа."""
    verts, faces, uvs = [], [], []

    def add_ring(r, z):
        row = []
        for i in range(n + 1):
            th = a0 + (a1 - a0) * i / n
            row.append(len(verts))
            verts.append((r * math.cos(th), r * math.sin(th), z))
            uvs.append((z * 2.0, th * r))
        return row

    out_lo = add_ring(r_out, z0)
    out_hi = add_ring(r_out, z1)
    in_lo = add_ring(r_in, z0)
    in_hi = add_ring(r_in, z1)
    for i in range(n):
        faces.append((out_lo[i], out_lo[i + 1], out_hi[i + 1]))
        faces.append((out_lo[i], out_hi[i + 1], out_hi[i]))
        faces.append((in_lo[i + 1], in_lo[i], in_hi[i]))
        faces.append((in_lo[i + 1], in_hi[i], in_hi[i + 1]))
        faces.append((out_hi[i], out_hi[i + 1], in_hi[i + 1]))
        faces.append((out_hi[i], in_hi[i + 1], in_hi[i]))
        faces.append((out_lo[i + 1], out_lo[i], in_lo[i]))
        faces.append((out_lo[i + 1], in_lo[i], in_lo[i + 1]))
    # торцевые крышки на a0 и a1
    for idx, flip in ((0, False), (n, True)):
        q = (out_lo[idx], out_hi[idx], in_hi[idx], in_lo[idx])
        if flip:
            faces.append((q[0], q[2], q[1]))
            faces.append((q[0], q[3], q[2]))
        else:
            faces.append((q[0], q[1], q[2]))
            faces.append((q[0], q[2], q[3]))
    return verts, faces, uvs


def _tube_xz(stations, r_tube, y_off, n=10):
    """Труба вдоль планарного пути в плоскости xz (binormal = y).
    stations — список (x, z, tx, tz): позиция и касательная в каждой
    станции; кольца сшиваются последовательно."""
    verts, faces, uvs = [], [], []
    rows = []
    for x, z, tx, tz in stations:
        tl = math.hypot(tx, tz)
        tx, tz = tx / tl, tz / tl
        # нормаль в плоскости xz
        nx, nz = tz, -tx
        row = []
        for i in range(n):
            a = 2 * math.pi * i / n
            ca, sa = math.cos(a), math.sin(a)
            row.append(len(verts))
            verts.append((x + r_tube * ca * nx,
                          y_off + r_tube * sa,
                          z + r_tube * ca * nz))
            uvs.append((x + z, a * r_tube))
        rows.append(row)
    for j in range(len(rows) - 1):
        for i in range(n):
            a0, a1 = rows[j][i], rows[j][(i + 1) % n]
            b0, b1 = rows[j + 1][i], rows[j + 1][(i + 1) % n]
            faces.append((a0, b1, b0))
            faces.append((a0, a1, b1))
    # торцы-крышки
    for row, flip in ((rows[0], True), (rows[-1], False)):
        cen = len(verts)
        cxm = sum(verts[i][0] for i in row) / n
        cym = sum(verts[i][1] for i in row) / n
        czm = sum(verts[i][2] for i in row) / n
        verts.append((cxm, cym, czm))
        uvs.append((0.0, 0.0))
        for i in range(n):
            if flip:
                faces.append((cen, row[(i + 1) % n], row[i]))
            else:
                faces.append((cen, row[i], row[(i + 1) % n]))
    return verts, faces, uvs


def _j_rail(x_post, z0, z_arc_start, r_arc, reach, r_tube, y_off):
    """J-поручень: вертикальная стойка от палубы, дуга 90° к чаше,
    горизонтальный хват над ступенями. Путь в плоскости xz."""
    st = []
    # вертикаль: 3 станции
    for t in (0.0, 0.5, 1.0):
        st.append((x_post, z0 + (z_arc_start - z0) * t, 0.0, 1.0))
    # дуга: центр (x_post - r_arc, z_arc_start), угол 0..pi/2
    for k in range(1, 7):
        a = (math.pi / 2) * k / 6
        px = x_post - r_arc + r_arc * math.cos(a)
        pz = z_arc_start + r_arc * math.sin(a)
        # касательная — производная по углу
        tx, tz = -math.sin(a), math.cos(a)
        st.append((px, pz, tx, tz))
    # горизонталь к чаше
    x_end = x_post - r_arc - reach
    z_top = z_arc_start + r_arc
    x_start = x_post - r_arc
    for t in (0.5, 1.0):
        st.append((x_start + (x_end - x_start) * t, z_top, -1.0, 0.0))
    return _tube_xz(st, r_tube, y_off)




def _pp_liner(r_pp, z_floor, z_ledge, z_top, ledge_w, n):
    """Полипропиленовая ванна: верхний цилиндр стенки, кольцевой уступ
    (сидушка на 450 мм от дна), узкий глубокий колодец ниже уступа,
    дно колодца. Все нормали внутрь чаши. z в локальной СК чаши."""
    r_well = r_pp - ledge_w
    verts, faces, uvs = [], [], []

    def add_ring(r, z):
        row = []
        for i in range(n + 1):
            th = 2 * math.pi * i / n
            row.append(len(verts))
            verts.append((r * math.cos(th), r * math.sin(th), z))
            uvs.append((th * r, z))
        return row

    # верхняя стенка: z_ledge..z_top, нормали внутрь
    lo = add_ring(r_pp, z_ledge)
    hi = add_ring(r_pp, z_top)
    for i in range(n):
        faces.append((lo[i + 1], lo[i], hi[i]))
        faces.append((lo[i + 1], hi[i], hi[i + 1]))
    # уступ: горизонтальное кольцо r_well..r_pp на z_ledge, нормаль вверх
    l_out = add_ring(r_pp, z_ledge)
    l_in = add_ring(r_well, z_ledge)
    for i in range(n):
        faces.append((l_out[i], l_out[i + 1], l_in[i + 1]))
        faces.append((l_out[i], l_in[i + 1], l_in[i]))
    # стенка колодца: z_floor..z_ledge, нормали внутрь
    w_lo = add_ring(r_well, z_floor)
    w_hi = add_ring(r_well, z_ledge)
    for i in range(n):
        faces.append((w_lo[i + 1], w_lo[i], w_hi[i]))
        faces.append((w_lo[i + 1], w_hi[i], w_hi[i + 1]))
    # дно колодца
    cen = len(verts)
    verts.append((0.0, 0.0, z_floor))
    uvs.append((0.0, 0.0))
    f_ring = add_ring(r_well, z_floor)
    for i in range(n):
        faces.append((cen, f_ring[i + 1], f_ring[i]))
    return verts, faces, uvs


def _nozzle(r_wall, az, z_c, h):
    """Стеновая форсунка возврата (Emaux/Aquaviva, 2"/Ø50): фланец Ø118
    на внутренней стенке + шарнирный глазок + корпус-стаб Ø50 сквозь
    стенку наружу 150 мм. az — азимут (math, CCW от +x), z_c — ось."""
    dx, dy = math.cos(az), math.sin(az)
    verts, faces, uvs = [], [], []
    # корпус: цилиндр Ø50 вдоль радиуса от r_wall+0.15 до r_wall-0.06
    n = 16
    rows = []
    for rr in (r_wall + 0.15, r_wall - 0.055):
        row = []
        for i in range(n):
            a = 2 * math.pi * i / n
            # кольцо в плоскости ⊥ радиусу: tangent + z
            tx, ty = -dy, dx
            row.append(len(verts))
            verts.append((rr * dx + 0.025 * math.cos(a) * tx,
                          rr * dy + 0.025 * math.cos(a) * ty,
                          z_c + 0.025 * math.sin(a)))
            uvs.append((rr, a))
        rows.append(row)
    for i in range(n):
        a0, a1 = rows[0][i], rows[0][(i + 1) % n]
        b0, b1 = rows[1][i], rows[1][(i + 1) % n]
        faces.append((a0, b1, b0))
        faces.append((a0, a1, b1))
    # фланец Ø118 на внутренней поверхности — диск-шайба
    rf = 0.059
    cen = len(verts)
    verts.append(((r_wall - 0.055) * dx, (r_wall - 0.055) * dy, z_c))
    uvs.append((0.0, 0.0))
    row = []
    for i in range(n + 1):
        a = 2 * math.pi * i / n
        tx, ty = -dy, dx
        row.append(len(verts))
        verts.append(((r_wall - 0.056) * dx + rf * math.cos(a) * tx,
                      (r_wall - 0.056) * dy + rf * math.cos(a) * ty,
                      z_c + rf * math.sin(a)))
        uvs.append((0.0, a))
    for i in range(n):
        faces.append((cen, row[i], row[i + 1]))
    return verts, faces, uvs


def _drain_grate(z_floor, n=32):
    """Донный слив EM2837: решётка Ø229 в дне колодца — диск с бортиком."""
    verts, faces, uvs = [], [], []
    r = 0.2294 / 2
    z = z_floor + 0.012
    cen = len(verts)
    verts.append((0.0, 0.0, z))
    uvs.append((0.5, 0.5))
    for i in range(n + 1):
        th = 2 * math.pi * i / n
        verts.append((r * math.cos(th), r * math.sin(th), z))
        uvs.append((0.5 + 0.5 * math.cos(th), 0.5 + 0.5 * math.sin(th)))
    for i in range(n):
        faces.append((cen, i + 1, i + 2))
    return verts, faces, uvs


def _mesh(rows):
    verts, faces, uvs = [], [], []
    for v, f, uv in rows:
        base = len(verts)
        verts += v
        faces += [(a + base, b + base, c + base) for a, b, c in f]
        uvs += uv
    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces),
                        process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=np.array(uvs))
    return m


def build_pool(pool, z_bottom):
    """Все меши одной купели. Возвращает список (suffix, mesh, matkey,
    meta). z_bottom — низ чаши в мировой СК экспорта."""
    d = pool["diameter"]
    h = pool["depth"]
    r_out = d / 2
    wall = 0.042            # шпонка 42 мм по референсам бондарей
    r_in = r_out - wall
    cx, cy = pool["center"]
    n = 64
    out = []

    # --- бочка: стенки + дно, текстура доски вертикально ---
    rows = [_ring_cylinder(r_out, 0.0, h, n, r_in=r_in, cap_bottom=True)]
    shell = _mesh(rows)
    shell.apply_translation((cx, cy, z_bottom))
    out.append(("shell", shell, "wood",
                "чаша-бочка, шпонка 42 мм, термодерево"))

    # --- обручи нержавейка: два пояса 50×4 мм ---
    hoops = []
    for zh in (0.30, 1.05):
        v, f, uv = _ring_cylinder(r_out + 0.004, zh, zh + 0.05, n,
                                  r_in=r_out - 0.004)
        hoops.append((v, f, uv))
    hm = _mesh(hoops)
    hm.apply_translation((cx, cy, z_bottom))
    out.append(("hoops", hm, "steel",
                "стяжные обручи нержавейка 50×4 мм, 2 шт"))

    # --- T-профиль: фланец борта из полипропилена поверх обшивки,
    # свес наружу за шпонку (сечение чаши — буква T) ---
    v, f, uv = _ring_cylinder(r_out + 0.055, h - 0.04, h + 0.008, n,
                              r_in=r_in - 0.02)
    rim = _mesh([(v, f, uv)])
    rim.apply_translation((cx, cy, z_bottom))
    out.append(("rim", rim, "pp",
                "фланец борта PP, свес 55 мм за обшивку (T-сечение)"))

    # --- полипропиленовая ванна: голубой лайнер с кольцевым уступом-
    # сидушкой на 450 мм от дна и узким глубоким колодцем ниже ---
    lang = math.radians(float(pool.get("ladder_ang", 90.0)))
    rot = trimesh.transformations.rotation_matrix(lang, (0, 0, 1))
    z_floor = 0.04                        # внутреннее дно (толщина днища)
    z_ledge = z_floor + 0.45              # сидушка — высота 450 от дна
    z_top = h - 0.045                     # под фланцем борта
    r_pp = r_in - 0.003
    v, f, uv = _pp_liner(r_pp, z_floor, z_ledge, z_top, 0.20, n)
    liner = _mesh([(v, f, uv)])
    liner.apply_translation((cx, cy, z_bottom))
    out.append(("liner", liner, "pp",
                "ванна PP: уступ-сидушка 450 мм, колодец ниже"))

    # --- форсунка стеновая возвратная (Emaux/Aquaviva, 2"/Ø50):
    # ось 200–300 мм ниже зеркала воды (рекомендация Emaux);
    # зеркало −200 от борта → ось на −450 от борта ---
    naz = math.radians(float(pool.get("nozzle_az", 270.0)))
    z_nozzle = h - 0.45
    v, f, uv = _nozzle(r_pp, naz, z_nozzle, h)
    noz = _mesh([(v, f, uv)])
    noz.apply_translation((cx, cy, z_bottom))
    out.append(("nozzle", noz, "abs",
                "форсунка стеновая Aquaviva/Emaux 2\" (Ø50), ось −450 мм от борта"))

    # --- донный слив Aquaviva EM2837 (решётка Ø229, G2) в дне колодца ---
    v, f, uv = _drain_grate(z_floor)
    dr = _mesh([(v, f, uv)])
    dr.apply_translation((cx, cy, z_bottom))
    out.append(("drain", dr, "abs",
                "слив донный Aquaviva EM2837 Ø229, подключение G2\" снизу"))


    # --- стремянка через борт: нержавейка Ø38, J-загиб над обручом ---
    # вертикаль снаружи от палубы, полу-дуга над бортом, вертикаль внутри
    # до уровня воды — вход/выход по ступеням-перекладинам с двух сторон
    lad = []
    rails = []
    r_tube = 0.019
    half_w = 0.21                        # половина ширины стремянки
    x_out = r_out + 0.15 + r_tube        # стойка снаружи, 150 мм от шпонки
    x_in = r_in - 0.15 - r_tube          # стойка внутри, 150 мм от стенки
    z_deck = 0.04                        # палуба ~ низ+0.04
    z_arc = h + 0.10                     # начало дуги выше борта
    z_in_end = 0.50                      # низ внутренней части — у сиденья
    xc = (x_out + x_in) / 2
    rc = (x_out - x_in) / 2

    def ladder_stations():
        st = []
        # наружная вертикаль: от палубы до дуги
        nz = 6
        for k in range(nz + 1):
            z = z_deck + (z_arc - z_deck) * k / nz
            st.append((x_out, z, 0.0, 1.0))
        # полу-дуга 180°: центр (xc, z_arc), радиус rc
        for k in range(1, 12):
            a = math.pi * k / 12
            px = xc + rc * math.cos(a)
            pz = z_arc + rc * math.sin(a)
            tx, tz = -math.sin(a), math.cos(a)
            st.append((px, pz, tx, tz))
        # внутренняя вертикаль вниз до z_in_end
        for k in range(1, 6):
            z = z_arc + (z_in_end - z_arc) * k / 5
            st.append((x_in, z, 0.0, -1.0))
        return st

    st = ladder_stations()
    for sy in (-half_w, half_w):
        v, f, uv = _tube_xz(st, r_tube, sy)
        rails.append((v, f, uv))
    # перекладины Ø25 шаг 280: снаружи от палубы до дуги, внутри до воды
    rung_zs = []
    z = z_deck + 0.26
    while z < z_arc - 0.08:
        rung_zs.append((x_out, z))
        z += 0.28
    z = z_arc - 0.18
    while z > z_in_end + 0.10:
        rung_zs.append((x_in, z))
        z -= 0.28
    for xr, zr in rung_zs:
        # плоская ступень-полка 340×90×25 между стойками
        tread = trimesh.creation.box(extents=(0.09, 2 * half_w - 0.02, 0.025))
        tread.apply_translation((xr, 0.0, zr))
        rails.append((tread.vertices.tolist(), tread.faces.tolist(),
                      [(vx, vz) for vx, vy, vz in tread.vertices]))
    rails_m = _mesh(rails)
    if abs(lang) > 1e-9:
        rails_m.apply_transform(rot)
    rails_m.apply_translation((cx, cy, z_bottom))
    out.append(("ladder", rails_m, "steel",
                "стремянка через борт нержавейка Ø38, ступени плоские 340×90×25 шаг 280"))

    # --- вода: зеркало ниже борта на 200 мм ---
    wl = h - 0.20
    v, f, uv = _disc(r_pp - 0.01, wl, n=48)
    wm = _mesh([(v, f, uv)])
    wm.apply_translation((cx, cy, z_bottom))
    out.append(("water", wm, "water_" + pool["kind"],
                "зеркало воды −200 мм от борта"))
    return out
