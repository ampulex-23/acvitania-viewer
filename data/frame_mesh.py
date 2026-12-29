"""ЛСТК/сварной каркас из frame.yaml: члены → компаунд-ноды ферм пола,
стеновых/кровельных/потолочных панелей и единой кровли. Тонкостенное
C-сечение C89×41×1.5 по центровым линиям — тот же код, что даёт
compiler/ir.py для основного экспорта, но как чистая функция над
dict-документом (без прохода через IR).

Переносимо в Pyodide: зависимости numpy/trimesh (+mapbox_earcut для
торцов; в браузере — shim поверх JS earcut, см. viewer/src/liveedit.js).
Правила компаундов повторяют tools/export_building_glb.py — имена нод
совпадают со статическим GLB, иначе live-подмена не найдёт holder'ы.
"""
import math

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

try:
    import mapbox_earcut as _earcut
except ImportError:
    _earcut = None   # Pyodide: shim ставится из JS; без него — веерный fallback


def _channel_section(h, w, t, lip):
    """Тонкостенное C-сечение ЛСТК (стенка h, полка w, отбортовка lip,
    толщина t) как один простой 13-точечный полигон в локальных координатах
    (x — направление полок/открытой стороны, y — вдоль стенки), габарит
    отцентрован в (0,0)."""
    pts = [
        (0, 0), (0, h), (w, h), (w, h - t - lip),
        (w - t, h - t - lip), (w - t, h - t), (t, h - t),
        (t, t), (w - t, t), (w - t, t + lip), (w, t + lip),
        (w, 0), (0, 0),
    ]
    return [(x - w / 2, y - h / 2) for x, y in pts[:-1]]


def _oriented_channel(a, b, v_wide, h=0.089, w=0.041, t=0.001, lip=0.012):
    """Тонкостенный C-профиль по центровой линии a→b: честная вытяжка
    сечения (стенка вдоль v_wide, полки по нормали сечения). Возвращает
    (verts, faces) — замкнутая оболочка, торцы триангулированы earcut'ом
    в локальной плоскости сечения."""
    ax, ay, az = a
    bx, by, bz = b
    ux, uy, uz = bx - ax, by - ay, bz - az
    ln = math.sqrt(ux * ux + uy * uy + uz * uz) or 1e-9
    ux, uy, uz = ux / ln, uy / ln, uz / ln
    vx, vy, vz = v_wide
    d = vx * ux + vy * uy + vz * uz
    vx, vy, vz = vx - d * ux, vy - d * uy, vz - d * uz
    vl = math.sqrt(vx * vx + vy * vy + vz * vz)
    if vl < 1e-6:
        if abs(uz) < 0.9:
            vx, vy, vz = -uy, ux, 0.0
        else:
            vx, vy, vz = 1.0, 0.0, 0.0
        vl = math.sqrt(vx * vx + vy * vy + vz * vz) or 1e-9
    vx, vy, vz = vx / vl, vy / vl, vz / vl
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx

    sec = _channel_section(h, w, t, lip)   # (x=n-полки, y=v-стенка)
    npts = len(sec)
    verts = []
    for px, py, pz in (a, b):
        for sx, sy in sec:
            verts.append((
                px + nx * sx + vx * sy,
                py + ny * sx + vy * sy,
                pz + nz * sx + vz * sy))
    # боковые грани вдоль каждой кромки сечения
    faces = []
    for i in range(npts):
        j = (i + 1) % npts
        faces.append((i, j, npts + j, npts + i))
    # торцы: earcut-триангуляция вогнутого C-полигона в 2D сечения.
    # mapbox_earcut напрямую (не через trimesh.triangulate_polygon — тот
    # на тонких коридорах сечения добавляет лишние вершины и ломает
    # соответствие индексов, из-за чего включался мусорный веерный
    # fallback, затыкавший весь торец диагональными треугольниками).
    tris = None
    if _earcut is not None:
        try:
            ring = np.array(sec, dtype=np.float64)
            ends = np.array([len(sec)], dtype=np.uint32)
            idx = _earcut.triangulate_float64(ring, ends)
            if len(idx) and int(idx.max()) < npts:
                tris = idx.reshape(-1, 3)
        except Exception:
            tris = None
    if tris is not None:
        for ta, tb, tc in tris:
            faces.append((int(tc), int(tb), int(ta)))                     # торец a наружу −u
            faces.append((npts + int(ta), npts + int(tb), npts + int(tc)))  # торец b наружу +u
    else:
        # fallback: веер (выпуклых искажений на миллиметровых торцах
        # не видно, но shell остаётся замкнутой)
        for i in range(1, npts - 1):
            faces.append((0, i + 1, i))
    return verts, faces


def _steel_material():
    # steel_lgs нет в атласных цветах emit_gltf — члены каркаса идут
    # fallback-серым (200,200,200,255); повторяем точно
    return PBRMaterial(baseColorFactor=[200 / 255, 200 / 255, 200 / 255, 1.0],
                       metallicFactor=0.55, roughnessFactor=0.5)


def _paint(mesh, mat):
    mesh.visual = trimesh.visual.TextureVisuals(
        uv=np.zeros((len(mesh.vertices), 2)), material=mat)
    return mesh


def _num(tag):
    import re
    mm = re.search(r"(\d+)", tag)
    return int(mm.group(1)) if mm else 0


def build_frame_nodes(frame_doc, zcl):
    """frame.yaml-документ → {node_id: trimesh} компаундных нод каркаса.

    zcl — clearance здания: члены в frame-СК, в мир они уходят сдвинутыми
    на +clearance (тот же сдвиг делает IR для основного экспорта).
    Правила нод — как в export_building_glb.py:
      truss-ключ → truss-<tkey>; panel-ключ → roof-/ceiling-/wall-<pkey>
      (L2xx кровля, L1xx потолки парной); roof-sys без ключей — единый
      roof-all; прочие — индивидуальные frame_member-<sys>-NNNN в порядке
      членов файла.
    """
    frame = frame_doc["frame"]
    prof = frame.get("meta", {}).get("profile") or {}
    fw = float(prof.get("width", 0.089))
    fd = float(prof.get("depth", 0.041))
    fwall = float(prof.get("wall", 0.0015))
    mat = _steel_material()

    truss_m: dict[str, list] = {}
    panel_m: dict[str, list] = {}
    roof_l: list = []
    singles: dict[str, list] = {}
    counters: dict[str, int] = {}

    for fm in frame["members"]:
        a = (fm["a"][0], fm["a"][1], fm["a"][2] + zcl)
        b = (fm["b"][0], fm["b"][1], fm["b"][2] + zcl)
        ln = math.dist(a, b)
        if ln < 0.02:
            continue
        vw = fm.get("v89") or (1.0, 0.0, 0.0)
        v, f = _oriented_channel(a, b, vw, h=fw, w=fd, t=fwall, lip=0.012)
        # fan-триангуляция n-угольников — конвенция emit_gltf._mesh,
        # чтобы разбиение граней совпадало со статическим GLB
        tris = []
        for fc in f:
            for i in range(1, len(fc) - 1):
                tris.append((fc[0], fc[i], fc[i + 1]))
        mesh = trimesh.Trimesh(vertices=np.array(v), faces=np.array(tris),
                               process=False)
        tkey = fm.get("truss")
        pkey = fm.get("panel") if not tkey else None
        sysname = fm.get("sys") or "base"
        if tkey:
            truss_m.setdefault(tkey, []).append(mesh)
        elif pkey:
            panel_m.setdefault(pkey, []).append(mesh)
        elif sysname.startswith("roof"):
            roof_l.append(mesh)
        else:
            idx = counters.get(sysname, 0)
            counters[sysname] = idx + 1
            singles[f"frame_member-{sysname}-{idx:04d}"] = [mesh]

    out = {}
    for tkey in sorted(truss_m, key=_num):
        meshes = truss_m[tkey]
        out[f"truss-{tkey}"] = (trimesh.util.concatenate(meshes)
                                if len(meshes) > 1 else meshes[0])
    for pkey in sorted(panel_m, key=_num):
        meshes = panel_m[pkey]
        merged = (trimesh.util.concatenate(meshes)
                  if len(meshes) > 1 else meshes[0])
        is_roof = len(pkey) == 4 and pkey.startswith("L2")
        is_ceiling = len(pkey) == 4 and pkey.startswith("L1")
        node = (f"roof-{pkey}" if is_roof
                else f"ceiling-{pkey}" if is_ceiling else f"wall-{pkey}")
        out[node] = merged
    if roof_l:
        out["roof-all"] = (trimesh.util.concatenate(roof_l)
                           if len(roof_l) > 1 else roof_l[0])
    for node, meshes in singles.items():
        out[node] = meshes[0]
    return {node: _paint(m, mat) for node, m in out.items()}
