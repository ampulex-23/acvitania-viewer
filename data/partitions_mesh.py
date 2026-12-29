"""Внутренние перегородки: меши слоёв пирога по нодам — вата в толще
каркаса C89 + обшивка сторон по программе комнат (ГКЛВ, аквапанель/
керамогранит, вагонка+фольга парных). Координаты как у сэндвича:
локальная (u вдоль стены, w по нормали plus, z вверх) → мир одной
матрицей, z += clearance.

Вынесено из монолита tools/export_building_glb.py — модуль зависит
только от numpy/trimesh/shapely и материалов sandwich_mesh, переносим
в Pyodide (live-редактор перегородок, viewer/src/liveedit.js).
"""
import numpy as np
import trimesh
from shapely.geometry import box as shp_box, Polygon as ShpPoly
from trimesh.creation import extrude_polygon

try:
    from .sandwich_mesh import (  # noqa: F401
        SW_UV, _sandwich_material, _wagonka_material, _tile_material)
except ImportError:
    pass  # Pyodide flat exec: имена уже в глобальном пространстве


def build_interior_partitions(doc, zcl):
    """Меши внутренних перегородок — по ноде на слой/сторону.
    Пирог: вата 50 мм в толще каркаса C89 (стойки уже в каркасе),
    обшивка сторон по программе комнат — зонирование из генератора.
    Координаты — как у сэндвича: локальная (u вдоль стены, w по нормали
    plus, z вверх) → мир одной матрицей, z += clearance."""
    from shapely.geometry import box as shp_box, Polygon as ShpPoly
    from trimesh.creation import extrude_polygon

    fd = doc["frame_depth"]
    wool_t = doc["wool_t"]
    fin = doc["finish"]
    out = {}

    for panel in doc["panels"]:
        L = panel["len"]
        z0 = panel["z0"]
        tops = panel["tops"]
        openings = panel.get("openings", [])

        def ztop(u):
            for (ua, za), (ub, zb) in zip(tops, tops[1:]):
                if ua - 1e-9 <= u <= ub + 1e-9:
                    if ub - ua < 1e-9:
                        return za
                    return za + (zb - za) * (u - ua) / (ub - ua)
            return tops[-1][1]

        # контур стены в (u,z): низ прямой, верх — ломаная по станциям КСП
        pts = [(0.0, z0), (L, z0)]
        for u, z in reversed(tops):
            pts.append((u, z))
        shell = ShpPoly(pts)
        for op in openings:
            shell = shell.difference(
                shp_box(op["u0"], op["z0"], op["u1"], op["z1"]))
        if shell.is_empty:
            continue

        # T-примыкания: два реза на торец — вата/каркас по грани каркаса
        # сквозной стены, обшивка до её финишной плоскости
        jn = panel.get("junctions", {})
        uf0, uf1 = 0.0, L
        us0, us1 = 0.0, L
        if "start" in jn:
            uf0 = jn["start"]["frame"]
            us0 = jn["start"]["finish"]
        if "end" in jn:
            uf1 = jn["end"]["frame"]
            us1 = jn["end"]["finish"]
        shell_frame = shell.intersection(
            shp_box(uf0, z0 - 0.01, uf1, 10.0))
        shell_fin = shell.intersection(
            shp_box(us0, z0 - 0.01, us1, 10.0))

        # мировая матрица: local (u, w, z) → world
        ax, ay = panel["anchor"]
        ux, uy = panel["u"]
        nx, ny = panel["n"]
        W = np.array([
            [ux, nx, 0.0, ax],
            [uy, ny, 0.0, ay],
            [0.0, 0.0, 1.0, zcl],
            [0.0, 0.0, 0.0, 1.0],
        ])

        buckets = {}

        def use(key):
            if key not in buckets:
                buckets[key] = {"verts": [], "faces": [], "uvs": []}
            return buckets[key]

        def add_slab(key, wc, t, poly):
            if poly.is_empty:
                return
            polys = ([poly] if poly.geom_type == "Polygon"
                     else list(poly.geoms))
            b = use(key)
            bk0 = key.split("-")[0] if key != "insulation" else key
            uv = (0.5, SW_UV.get(bk0, 0.76))
            A = np.array([
                [1.0, 0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, wc - t / 2],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ])
            for pp in polys:
                m = extrude_polygon(pp, t)
                m.apply_transform(A)
                base = len(b["verts"])
                for v in m.vertices:
                    b["verts"].append(tuple(v))
                    if bk0 == "wagonka":
                        b["uvs"].append((v[0] / 1.7, v[2] / 0.096))
                    elif bk0 == "tile":
                        b["uvs"].append((v[0] / 1.2, v[2] / 0.9))
                    else:
                        b["uvs"].append(uv)
                for f in m.faces:
                    b["faces"].append((int(f[0]) + base, int(f[1]) + base,
                                       int(f[2]) + base))

        # вата — в толще каркаса, центрована (у стен парных — на всю
        # глубину каркаса, тепловая граница; wool_t приходит из панели)
        if not shell_frame.is_empty:
            add_slab("insulation", 0.0, panel.get("wool_t", wool_t),
                     shell_frame)

        # обшивка сторон по зонам
        for side, sgn in (("plus", +1.0), ("minus", -1.0)):
            face = sgn * fd / 2
            for seg in panel["sides"][side]:
                spec = fin[seg["zone"]]
                strip = shp_box(seg["u0"] - 0.01, z0 - 0.01,
                                seg["u1"] + 0.01, 10.0)
                poly = shell_fin.intersection(strip)
                if poly.is_empty:
                    continue
                t = spec["t"]
                key = spec["key"] + "-" + side
                wfin = face + sgn * t / 2
                add_slab(key, wfin, t, poly)
                if spec.get("foil"):
                    wf = face + sgn * 0.0005
                    add_slab("foil-" + side, wf, 0.001, poly)

        for key, bk in buckets.items():
            if not bk["faces"]:
                continue
            m = trimesh.Trimesh(vertices=np.array(bk["verts"]),
                                faces=np.array(bk["faces"]), process=False)
            basekey = key.split("-")[0] if key != "insulation" else key
            if basekey == "wagonka":
                mat = _wagonka_material()
            elif basekey == "tile":
                            mat = _tile_material()
            else:
                mat = _sandwich_material()
            m.visual = trimesh.visual.TextureVisuals(
                uv=np.array(bk["uvs"]), material=mat)
            m.apply_transform(W)
            out[f"partition-{panel['panel']}-{key}"] = (panel, key, m)
    return out
