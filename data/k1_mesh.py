"""Сети ВК/К1: меши точек выводов, колодцев септика и древовидной
канализации (стволы с постоянным уклоном + врезки косыми тройниками 45°
по потоку + ревизии).

Вынесено из монолита tools/export_building_glb.py при переструктуризации
компилятора — модуль зависит только от numpy/trimesh и переносим в
Pyodide (браузерный live-редактор сетей, viewer/src/liveedit.js).

Интерфейс — чистые функции: данные JSON внутрь, (меши, паспорта) наружу;
никакого доступа к scene/parts экспортёра.
"""
import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

DECK_Z = 0.6          # чистая палуба террасы
Z_FLOOR = 0.62        # чистый пол мокрой зоны (вывод ревизий)

VK_COLORS = {
    "B1": [0.15, 0.35, 0.95, 1.0],   # ХВС — синий
    "T3": [0.90, 0.15, 0.15, 1.0],   # ГВС — красный
    "K1": [0.35, 0.55, 0.20, 1.0],   # канализация — зелёный
}
VK_NAMES = {"B1": "ХВС", "T3": "ГВС", "K1": "К1"}
GRP_K1 = ["Водоснабжение и канализация", "Канализация"]
GRP_VK = ["Водоснабжение и канализация"]


def _pbr(rgba):
    return PBRMaterial(baseColorFactor=rgba, metallicFactor=0.1,
                       roughnessFactor=0.45)


def _paint(mesh, mat):
    mesh.visual = trimesh.visual.TextureVisuals(
        uv=np.zeros((len(mesh.vertices), 2)), material=mat)
    return mesh


def _pipe(a, b, r):
    a = np.array(a, dtype=float)
    b = np.array(b, dtype=float)
    vec = b - a
    L = float(np.linalg.norm(vec))
    if L < 1e-6:
        return None
    cyl = trimesh.creation.cylinder(radius=r, height=L, sections=16)
    rot = trimesh.geometry.align_vectors([0, 0, 1], vec / L)
    if rot is not None:
        cyl.apply_transform(rot)
    cyl.apply_translation((a + b) / 2)
    return cyl


def _joint(p, r):
    s = trimesh.creation.icosphere(subdivisions=1, radius=r * 1.15)
    s.apply_translation(p)
    return s


# ---------------------------------------------------------------- ВК выводы
def build_vk_fixtures(vkdoc):
    """Спец-маркеры точек подвода/отвода: шар на точке + жёрдочка-локатор.
    Возвращает (geoms, parts): node id -> меши / паспорт."""
    geoms, parts = {}, {}
    for fx in vkdoc["fixtures"]:
        x, y, z = fx["pos"]
        col = VK_COLORS.get(fx["system"], [0.8, 0.8, 0.8, 1.0])
        mat = _pbr(col)
        meshes = []
        head = trimesh.creation.icosphere(subdivisions=2, radius=0.055)
        head.apply_translation((x, y, z))
        meshes.append(head)
        # точки над палубой (кран h600, обливка h2300) — вертикальная
        # труба Ø50 вниз под палубу к трассе в пролёте ферм; точки
        # сети под палубой — короткая риска вниз
        pr = 0.025
        truss_bottom = 0.258   # низ напольных ферм — низ выводов К1
        elevated = z > DECK_Z + 0.05
        if fx["system"] == "K1":
            # каналка: вывод вниз до нижней грани напольной фермы
            h = z - truss_bottom
        elif elevated:
            # труба сквозь пол до уровня подводов сети в пролёте
            # ферм (z 0.52 — как у точек ХВС/ГВС под палубой)
            h = z - 0.52
        else:
            h = 0.2
        stub = trimesh.creation.cylinder(radius=pr, height=h, sections=16)
        stub.apply_translation((x, y, z - h / 2))
        meshes.append(stub)
        geoms[fx["id"]] = [_paint(m, mat) for m in meshes]

        sysname = VK_NAMES.get(fx["system"], fx["system"])
        if elevated:
            posnote = (f"над палубой, h = {round((z - DECK_Z) * 1000)} "
                       "мм от пола террасы")
            stubnote = ("_Труба Ø50 вертикально вниз от вывода под "
                        "палубу — к трассе в пролёте ферм._")
        else:
            posnote = "под палубой, в пространстве ферм"
            stubnote = ("_Риска Ø50 вертикально вниз от шарика — маркер "
                        "точки сети под палубой, не инженерный элемент._")
        doc_md = "\n".join([
            f"# {fx['title']}",
            "",
            f"**Система:** {sysname} · **позиция:** "
            f"x {x:.2f}, y {y:.2f}, z {z:.2f} м ({posnote})",
            "",
            "**Текст сантех-плана:**",
            "",
        ] + [ln for ln in fx["passport"].replace("\n- ", "\n\n- ").split("\n")] + [
            "",
            stubnote,
        ])
        parts[fx["id"]] = {
            "kind": "vk_fixture",
            "sys": "vk",
            "module": "pool",
            "grp": (GRP_K1 if fx["system"] == "K1"
                    else [GRP_VK[0], {"B1": "ХВС", "T3": "ГВС"}.get(
                        fx["system"], fx["system"])]),
            "label": fx["title"],
            "material": {"B1": "точка вывода ХВС", "T3": "точка вывода ГВС",
                         "K1": "выпуск канализации"}.get(fx["system"], ""),
            "profile": f"система {sysname}",
            "system": fx["system"],
            "doc": doc_md,
        }
    return geoms, parts


# ---------------------------------------------------------------- колодцы
def build_k1_wells(kwdoc):
    """Смотровые/приёмные колодцы септика: гофрошахта оранжевая + люк."""
    mat_shaft = PBRMaterial(baseColorFactor=[0.85, 0.36, 0.10, 1.0],
                            metallicFactor=0.0, roughnessFactor=0.55)
    mat_lid = PBRMaterial(baseColorFactor=[0.10, 0.10, 0.11, 1.0],
                          metallicFactor=0.0, roughnessFactor=0.6)
    geoms, parts = {}, {}
    for w in kwdoc["wells"]:
        x, y = w["pos"]
        gz = w["ground_z"]
        r_shaft = w["shaft_d"] / 2
        depth = w["depth"]
        meshes = []
        # тело шахты — гладкая труба-основа от люка вниз в грунт
        body = trimesh.creation.cylinder(
            radius=r_shaft, height=depth, sections=28)
        body.apply_translation((x, y, gz - depth / 2 + 0.10))
        meshes.append((body, mat_shaft))
        # гофра: набор торических реборд с шагом ~55 мм по шахте
        rib_r = 0.018
        n_ribs = max(3, int(depth / 0.055))
        for i in range(n_ribs):
            zr = gz + 0.10 - 0.03 - i * (depth - 0.06) / max(1, n_ribs - 1)
            tor = trimesh.creation.torus(
                major_radius=r_shaft + rib_r * 0.2,
                minor_radius=rib_r,
                major_sections=28, minor_sections=8)
            tor.apply_translation((x, y, zr))
            meshes.append((tor, mat_shaft))
        # раструбная горловина под люком
        neck = trimesh.creation.cylinder(
            radius=r_shaft + 0.012, height=0.10, sections=28)
        neck.apply_translation((x, y, gz + 0.05))
        meshes.append((neck, mat_shaft))
        # люк: чёрная крышка с лёгким куполом, слегка над землёй
        lid = trimesh.creation.cylinder(
            radius=w["lid_d"] / 2, height=0.045, sections=28)
        lid.apply_translation((x, y, gz + 0.10 + 0.022))
        meshes.append((lid, mat_lid))
        # лёгкий купол крышки — сплющенная полусфера
        cap = trimesh.creation.icosphere(subdivisions=2,
                                         radius=w["lid_d"] / 2 * 0.96)
        cap.vertices[:, 2] *= 0.18  # сплющиваем по z
        # отрезаем нижнюю половину, оставляем купол
        cap = cap.slice_plane((0, 0, 0), (0, 0, 1))
        cap.apply_translation((x, y, gz + 0.10 + 0.045))
        meshes.append((cap, mat_lid))
        geoms[w["id"]] = [_paint(pm, mt) for pm, mt in meshes]
        parts[w["id"]] = {
            "kind": "k1_well",
            "sys": "vk",
            "module": "pool",
            "grp": GRP_K1,
            "label": w["title"],
            "material": "гофрошахта PP оранжевая + люк PP чёрный",
            "profile": f"Ø{int(w['shaft_d']*1000)} мм, глубина шахты {w['depth']} м",
            "doc": "\n".join([
                f"# {w['title']}",
                "",
                f"**Позиция:** x {x:.3f}, y {y:.3f} м, "
                f"крышка на z {gz + 0.145:.2f} м (чуть выше условной земли).",
                "",
                w["note"],
                "",
                "**Подключение по СП 32.13330:** ввод ветвей под углом "
                "не менее 90° к отводящей, соединение разных диаметров "
                "по шелыгам (верх к верху). Отметки лотков — обязательная "
                "привязка перед прокладкой ветвей.",
            ]),
        }
    return geoms, parts


# ---------------------------------------------------------------- сеть К1
def build_k1_network(kb, wells_by_id, fx_by_id):
    """Древовидная канализация: стволы с постоянным уклоном + врезки
    косыми тройниками + ревизии. Ветви приборов и колена-переходы
    компаундятся в ноды выводов (выбор слива подсвечивает ветвь).

    Возвращает (geoms, parts, doc_appends): geoms — node id -> меши
    (у выводов это ТОЛЬКО сетевые добавки — базовые маркеры строит
    build_vk_fixtures); doc_appends — дописки в паспорта выводов."""
    mat_k1p = _pbr([0.35, 0.55, 0.20, 1.0])
    geoms, parts, doc_appends = {}, {}, {}
    z0 = kb["truss_bottom_z"]

    def put(node, meshes):
        geoms.setdefault(node, [])
        for pm in meshes:
            if pm is not None:
                geoms[node].append(_paint(pm, mat_k1p))

    for mn in kb["mains"]:
        wl = wells_by_id.get(mn["well"])
        if not wl:
            continue
        cx, cy = wl["pos"]
        sx, sy = mn["start"]
        dxm, dym = cx - sx, cy - sy
        dist = float(np.hypot(dxm, dym))
        ux, uy = dxm / dist, dym / dist
        slope_m = mn["slope"]
        pr_m = mn["pipe_d"] / 2
        dd = min(kb["drop_dist"], dist * 0.4)
        run = dist - dd
        zs = mn["start_z"]
        bend_xy = (sx + ux * run, sy + uy * run)
        bend = (bend_xy[0], bend_xy[1], zs - run * slope_m)
        start3 = (sx, sy, zs)
        r_shaft = wl["shaft_d"] / 2
        ent = (cx - ux * r_shaft, cy - uy * r_shaft, kb["entry_z"])
        # колено-переход в начале: вертикальная труба стартового
        # прибора не может торчать в торец горизонтального ствола —
        # диагональный слепок-отвод уводит её вниз-вперёд в тело
        # ствола (как плавный отвод 45°), горизонтальная часть
        # начинается ниже по потоку. Отвод — в ноде самого прибора
        t_in = 0.0
        sf = mn.get("start_fixture")
        if sf and sf in fx_by_id:
            t_in = 0.35
            join_xy = (sx + ux * t_in, sy + uy * t_in)
            join_z = zs - t_in * slope_m
            conn = [_pipe(start3, (join_xy[0], join_xy[1], join_z), pr_m),
                    _joint(start3, pr_m),
                    _joint((join_xy[0], join_xy[1], join_z), pr_m)]
            put(sf, conn)
            doc_appends[sf] = (
                f"\n\n**Ствол «{mn['title']}»** начинается от этого "
                "вывода: плавный отвод вниз-вперёд переходит в "
                "горизонтальную самотёчную часть.")
        start3 = (sx + ux * t_in, sy + uy * t_in, zs - t_in * slope_m)
        trunk = [_pipe(start3, bend, pr_m), _pipe(bend, ent, pr_m),
                 _joint(bend, pr_m)]
        put(mn["id"], trunk)
        # паспорт ствола
        taps_names = []
        for tp in mn["taps"]:
            f0 = fx_by_id.get(tp["fixture"])
            if f0:
                taps_names.append(f0["title"])
        parts[mn["id"]] = {
            "kind": "k1_main",
            "sys": "vk",
            "module": "pool",
            "grp": GRP_K1,
            "label": mn["title"],
            "material": "PP/ПВХ канализационная, хомуты к кассете 0.8-1 м",
            "profile": f"Ø{int(mn['pipe_d']*1000)} мм, уклон {slope_m}",
            "doc": "\n".join([
                f"# {mn['title']}",
                "",
                f"Ствол Ø{int(mn['pipe_d']*1000)} мм, уклон {slope_m}, "
                f"длина горизонтального участка {run:.2f} м, перепад "
                f"{run*slope_m*1000:.0f} мм — затем сброс в горловину колодца.",
                "",
                "Врезки косыми тройниками 45° по потоку (от upstream к well):",
                "",
            ] + [f"- {t}" for t in taps_names] + [
                "",
                "Ревизия — у колодца и в верхнем конце ствола. Диаметр "
                "не уменьшается по потоку; стартовый сдвиг z выбран так, "
                "чтобы все ветви приборов входили в ствол сверху-сбоку.",
            ]),
        }
        # ветви приборов — в ноды выводов
        for tp in mn["taps"]:
            fx = fx_by_id.get(tp["fixture"])
            if not fx or tp["fixture"] == mn.get("start_fixture"):
                continue
            fxp, fyp = fx["pos"][0], fx["pos"][1]
            rx, ry = fxp - sx, fyp - sy
            tproj = rx * ux + ry * uy
            perp = abs(rx * uy - ry * ux)
            t_tie = tproj + perp  # смещение вниз по потоку — вход под 45°
            t_tie = min(max(t_tie, 0.15), run - 0.05)
            tie_xy = (sx + ux * t_tie, sy + uy * t_tie)
            tie_z = zs - t_tie * slope_m + pr_m * 0.4
            pr_t = tp.get("pipe_d", 0.05) / 2
            st = (fxp, fyp, z0)
            br_meshes = [_pipe(st, (tie_xy[0], tie_xy[1], tie_z), pr_t),
                         _joint((tie_xy[0], tie_xy[1], tie_z), pr_t)]
            put(tp["fixture"], br_meshes)
            doc_appends[tp["fixture"]] = (
                f"\n\n**Врезка в {mn['title'].split('—')[0].strip()}:** "
                f"косой тройник 45° по потоку в плане, отвод "
                f"Ø{int(tp.get('pipe_d', 0.05)*1000)} мм. Ствол — "
                f"самотёчный, уклон {slope_m}.")

        # ревизии/прочистки — вертикальные трубы от ствола вверх
        # к уровню чистого пола с заглушкой; вывод в мокрую зону
        # (люк в полу) или в подполье — по положению точки
        for ci, co in enumerate(mn.get("cleanouts") or []):
            tt = co["t"]
            if tt == "start":
                # если верхний конец ствола — выпуск прибора, ревизию
                # сдвигаем ниже по потоку за зону колена-перехода,
                # иначе она встаёт в тело вертикальной трубы прибора
                tc = 0.6 if mn.get("start_fixture") else 0.0
            elif tt == "bend":
                tc = run
            else:
                tc = float(tt)
            c_xy = (sx + ux * tc, sy + uy * tc)
            c_zb = zs - tc * slope_m + pr_m  # от верха ствола
            cr = min(mn["pipe_d"], 0.1) / 2
            bot = (c_xy[0], c_xy[1], c_zb)
            top = (c_xy[0], c_xy[1], Z_FLOOR)
            node = f"k1-cleanout-{mn['id']}-{ci}"
            cmesh = [_pipe(bot, top, cr),
                     _joint(top, cr * 1.35)]
            put(node, cmesh)
            parts[node] = {
                "kind": "k1_cleanout",
                "sys": "vk",
                "module": "pool",
                "grp": GRP_K1,
                "label": f"Ревизия К1 — {co.get('label', mn['title'])}",
                "material": "ПВХ/PP прочистка с резьбовой заглушкой",
                "profile": f"Ø{int(cr*2*1000)} мм, вывод z {Z_FLOOR}",
                "doc": "\n".join([
                    f"# Ревизия К1 — {co.get('label', '')}",
                    "",
                    f"Вертикальная прочистка Ø{int(cr*2*1000)} мм от "
                    f"ствола «{mn['title']}» до уровня чистого пола "
                    f"(z {Z_FLOOR}) с резьбовой заглушкой.",
                    "",
                    "Назначение: прочистка самотёчного ствола тросом ",
                    "по потоку/против потока. По СП 30.13330 на "
                    "горизонтальных участках прочистки ставятся в "
                    "концах линий, на поворотах и через 10-15 м для "
                    "Ø100 (5 м для Ø50). Люк в чистом полу мокрой "
                    "зоны — съёмная пробка заподлицо.",
                ]),
            }
    return geoms, parts, doc_appends
