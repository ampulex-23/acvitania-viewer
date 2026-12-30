"""Генерация членов каркаса из транскрипций КСП — переносимое ядро.

Чистый модуль (только math/данные-dict): исполняется и десктопным
конвейером tools/generate_frame.py, и браузерным live-редактором в
Pyodide. Скоринговая археология регистраций (вывод привязок по
IFC-членам) сюда НЕ входит — она bootstrap в tools/generate_ksp_*.py;
здесь регистрации — входные данные (data/ksp_registrations.json).

Билдеры извлечены без изменений из tools-генераторов:
стены build_panel_members{,_y_sloped,_diag}, кровля
build_roof_panel_members{,_dims}, потолки build_ceiling_panel_members,
ферма HN1 build_hn1. Оркестрация generate_frame_members воспроизводит
семантику seeded-конвейера: snapshotted cripple-стойки — legacy-вход,
skip_xy для диагонали, дедуп legacy против сгенерированных.
"""
import math
from statistics import median

# --- константы кровли (из tools/generate_ksp_roof.py) ---
SLOPE = 0.123                       # dz/dy уклон кровли (из IFC)
COSA = 1.0 / math.sqrt(1 + SLOPE * SLOPE)
SINA = SLOPE * COSA
PLANE_LO = 3.74                     # z = PLANE - SLOPE*y, слой нижних панелей
PLANE_HI = 3.83                     # слой верхних (на 90 мм выше)
ROW_ODD = ["L201", "L203", "L205", "L207", "L209", "L211", "L213", "L215"]
ROW_EVEN = ["L202", "L204", "L206", "L208", "L210", "L212", "L214", "L216"]

# --- константы фермы HN1 (из tools/fix_hn1_truss.py) ---
END_OVH = 21.5  # свес пояса за ось концевой стойки, мм (каждый торец)
Y_NORTH = 7.48  # линия северного торца заподлицо с обвязкой
# разворот фермы в плане — из исходной IFC-геометрии
ROT_A = math.radians(-9.32)
PIVOT = (0.513, Y_NORTH)   # северный торец оси фермы как в IFC
V89 = (round(math.cos(ROT_A), 3), round(math.sin(ROT_A), 3), 0.0)

def _diag_frame(a, b):
    """Ортонормированный план-базис диагональной стены: u вдоль оси, n поперёк."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    return (ux, uy), (-uy, ux), L


def _rot(px, py):
    """Точка оси неповёрнутой фермы (px — постоянный x регистрации, py)
    → повёрнутая вокруг PIVOT как жёсткое тело."""
    ca, sa = math.cos(ROT_A), math.sin(ROT_A)
    dx, dy = px - PIVOT[0], py - PIVOT[1]
    return (round(PIVOT[0] + dx * ca - dy * sa, 4),
            round(PIVOT[1] + dx * sa + dy * ca, 4))


def normalized_stud_centers(ksp_panel, length_mm):
    """Центры стоек с консервативным восстановлением терминальной пары.

    В L13 правая наружная кромка торцевой стойки осталась непарной: соседние
    стойки в пакете касаются друг друга, и общая кромка слилась. Такая
    самоспаренная кромка не может быть центром стойки — она вне/на границе
    панели. Для терминального случая центр восстанавливается на полширины
    профиля внутрь панели; прочие непарные кромки запрещают генерацию.
    """
    widths = [e[1] - e[0] for e in ksp_panel["stud_edges_mm"] if e[1] > e[0]]
    half_width = median(widths) / 2 if widths else 20.0
    out = []
    repairs = []
    for edges, center in zip(ksp_panel["stud_edges_mm"], ksp_panel["studs_x_mm"]):
        e0, e1 = edges
        if e0 != e1:
            out.append(center)
            continue
        length_est = ksp_panel["length_est_mm"]
        if e0 > length_est - 5.0:
            center = e0 - half_width
            repairs.append({"kind": "right_terminal_unpaired_edge", "edge": e0, "center": round(center, 1)})
        elif e0 < 5.0:
            center = e0 + half_width
            repairs.append({"kind": "left_terminal_unpaired_edge", "edge": e0, "center": round(center, 1)})
        else:
            # В зоне Т-стыков/проёмов кромки сливаются в пакет, и экстрактор
            # не всегда может их спарить. Сама станция при этом захвачена
            # корректно — доверяем центру, фиксируя ремонт для отчёта.
            repairs.append({"kind": "internal_unpaired_edge_trust_center",
                            "edge": e0, "center": round(center, 1)})
        out.append(round(center, 1))
    bad = [x for x in out if x < -1.0 or x > length_mm + 1.0]
    if bad:
        raise ValueError(f"центры стоек вне панели: {bad}")
    # Слияние центров ближе половины ширины профиля: в пакетах раскроя/джамбов
    # экстрактор иногда расщепляет одну физическую стойку на две станции
    # в нескольких миллиметрах друг от друга — две стойки там быть не могут.
    out = sorted(out)
    merged = []
    for c in out:
        if merged and c - merged[-1] < half_width:
            repairs.append({"kind": "merged_close_centers",
                            "a": round(merged[-1], 1), "b": round(c, 1),
                            "center": round((merged[-1] + c) / 2, 1)})
            merged[-1] = (merged[-1] + c) / 2
        else:
            merged.append(c)
    return merged, repairs


def clip_segment_rect(xa, za, xb, zb, width, height):
    """Liang–Barsky clipping отрезка в прямоугольник панели (x,z)."""
    dx, dz = xb - xa, zb - za
    u0, u1 = 0.0, 1.0
    for p, q in ((-dx, xa), (dx, width - xa), (-dz, za), (dz, height - za)):
        if abs(p) < 1e-12:
            if q < 0:
                raise ValueError("раскос полностью вне панели")
            continue
        u = q / p
        if p < 0:
            u0 = max(u0, u)
        else:
            u1 = min(u1, u)
    if u0 > u1:
        raise ValueError("раскос полностью вне панели")
    return (xa + u0 * dx, za + u0 * dz,
            xa + u1 * dx, za + u1 * dz)


def truss_chord_cap(za, xc, tracks):
    """Нижний пояс верхней фермы стены над станцией xc (чертёжные мм).

    Наименьший z_center частичного трека на уровне za или выше (допуск 40 мм
    вниз: пояс может совпадать с перемычкой проёма), чей x-run содержит
    станцию. Выше этого пояса работает только зигзаг Wb — вертикальных
    стоек в теле фермы по чертежу нет. None, если пояса над станцией нет.
    """
    caps = []
    for tr in tracks:
        if tr.get("kind") == "full":
            continue
        zc = float(tr["z_center"])
        # строго выше начала прогона с запасом на высоту трека: пояс,
        # совпадающий с перемычкой (Hd на z1 проёма), зазора не образует —
        # стоек нет вовсе, зигзаг Wb начинается прямо от перемычки (L3).
        # Приподнятый пояс образует зазор с короткими стойками (L15, L10).
        if zc <= za + 60.0:
            continue
        for rxa, rxb in tr.get("x_runs_mm") or []:
            if float(rxa) - 20.0 <= xc <= float(rxb) + 20.0:
                caps.append(zc)
    return min(caps) if caps else None


def snap_brace_end_to_track(x, z, tracks, length_mm, half=19.6, tol=130.0):
    """Втягивание конца раскоса в полосу горизонтального трека.

    Раскос физически прикручен к треку и не может висеть в теле проёма
    или ниже панели: растровая экстракция местами продлевает кромку раскоса
    за кромку трека (слияние с вертикалями/шум Hough). Если конец попадает
    в окно tol мм от кромки полосы трека, чей x-run содержит станцию, конец
    втягивается в полосу на 10 мм от кромки — то же заглубление, что у
    соседних зубьев зигзага. Концы, уже лежащие внутри полосы, не трогаем.
    """
    best = None
    for tr in tracks:
        zc = float(tr["z_center"])
        if tr.get("kind") == "full":
            runs = [(0.0, length_mm)]
        else:
            runs = tr.get("x_runs_mm") or []
        if not any(float(rxa) - 25.0 <= x <= float(rxb) + 25.0 for rxa, rxb in runs):
            continue
        zbot, ztop = zc - half, zc + half
        if zbot <= z <= ztop:
            return z
        if zbot - tol <= z < zbot:
            d, target = zbot - z, zbot + 10.0
        elif ztop < z <= ztop + tol:
            d, target = z - ztop, ztop - 10.0
        else:
            continue
        if best is None or d < best[0]:
            best = (d, target)
    return best[1] if best is not None else z


def clip_segment_sloped(xa, za, xb, zb, length, z0h, z1h):
    """Клиппинг отрезка в панель с наклонным верхом z <= ztop(x).

    ztop линейна по x от z0h до z1h; сначала Liang–Barsky в прямоугольник
    высотой max(z0h, z1h), затем аналитическое сечение полуплоскостью ската.
    """
    zmax = max(z0h, z1h)
    xa, za, xb, zb = clip_segment_rect(xa, za, xb, zb, length, zmax)

    def over(x, z):
        return z - (z0h + (z1h - z0h) * x / length)

    fa, fb = over(xa, za), over(xb, zb)
    if fa <= 0.0 and fb <= 0.0:
        return xa, za, xb, zb
    if fa > 0.0 and fb > 0.0:
        raise ValueError("раскос полностью над скатом панели")
    t = fa / (fa - fb)
    xi, zi = xa + t * (xb - xa), za + t * (zb - za)
    if fa > 0.0:
        xa, za = xi, zi
    else:
        xb, zb = xi, zi
    return xa, za, xb, zb


def roof_z(y, plane):
    return plane - SLOPE * y


def place_member(s0, z0, s1, z1, reg):
    """Чертёжные (s,z) мм -> здание (x,y,z_h) м. Возвращает пару точек."""
    out = []
    for smm, zmm in ((s0, z0), (s1, z1)):
        ss = reg["width_mm"] - smm if reg["mirror"] else smm
        x = reg["x0"] + ss / 1000.0
        y = reg["y0"] - zmm * COSA / 1000.0
        zh = reg["z0base"] + zmm * SINA / 1000.0
        out.append((x, y, zh))
    return out


def chord_z(x, chord):
    """Высота наклонного верхнего трека в чертёжной точке x (мм)."""
    z0, z1, w = chord["z0"], chord["z1"], chord.get("width", 0)
    if not w:
        return z0
    return z0 + (z1 - z0) * x / w


def place(xmm, zmm, zone):
    """Чертёжные (x,z) мм -> здание (x,y,z_h) м: x на восток, z на юг от
    северного края зоны, панель горизонтальна."""
    return (zone["x0"] + xmm / 1000.0, zone["y0"] - zmm / 1000.0, zone["z"])


def build_panel_members(mark, ksp_panel, dims, registration):
    """Детерминированные члены КСП для одной прямоугольной x-панели."""
    length_mm = float(dims[mark]["length"])
    height_mm = float(dims[mark]["height"])
    x0, x1 = registration["x0"], registration["x1"]
    y = registration["y"]
    mirror = registration["mirror"]
    def tx(xmm):
        xx = length_mm - xmm if mirror else xmm
        return x0 + xx / 1000.0

    def tz(zmm):
        return zmm / 1000.0

    members = []

    def add(a, b, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in a),
            "b": tuple(round(v, 3) for v in b),
            "v89": (0.0, 1.0, 0.0),
            "sys": sysname,
            "panel": mark,
        })

    # Все горизонтали строятся по извлечённым x-интервалам. Это принципиально:
    # даже строки с большой coverage на чертеже часто разорваны проёмами, а
    # нижний трек может начинаться только за дверным/оконным блоком.
    track_segments = 0
    for tr in sorted(ksp_panel["tracks"], key=lambda t: t["z_center"]):
        zc = tz(tr["z_center"])
        if tr.get("kind") == "full":
            # Непрерывный трек/ноггин по определению идёт до наружных граней
            # панели; растровые концы линии имеют пиксельную погрешность 1-3 мм
            # и не должны укорачивать каноническую КСП-длину.
            runs = [(0.0, length_mm)]
        else:
            runs = tr.get("x_runs_mm") or []
        for xa, xb in runs:
            xa = max(0.0, min(length_mm, float(xa)))
            xb = max(0.0, min(length_mm, float(xb)))
            if xb - xa < 50.0:
                continue
            add((tx(xa), y, zc), (tx(xb), y, zc), "wall_track")
            track_segments += 1

    studs, repairs = normalized_stud_centers(ksp_panel, length_mm)
    z1 = tz(height_mm)
    # проёмы из транскрипции dims: стойка, чей центр внутри оконного проёма,
    # полновысотной не бывает — по чертежу она существует только ниже
    # подоконного трека (и выше перемычки, если такая часть есть). Отметки
    # z0/z1 — центры sill/header треков в чертёжных мм, стойка в модели
    # стыкуется с ними визуально корректно.
    openings = dims[mark].get("openings", [])
    for xc in studs:
        x = tx(xc)
        spans = [(0.0, height_mm)]
        for op in openings:
            if op["x0"] + 40 < xc < op["x1"] - 40:
                clipped = []
                for za, zb in spans:
                    if zb <= op["z0"] or za >= op["z1"]:
                        clipped.append((za, zb))
                        continue
                    if za < op["z0"]:
                        clipped.append((za, float(op["z0"])))
                    if zb > op["z1"]:
                        clipped.append((float(op["z1"]), zb))
                spans = clipped
        for za, zb in spans:
            if zb - za < 40.0:
                continue
            # верхняя часть внутри проёма упирается в нижний пояс фермы:
            # если пояс совпадает с перемычкой (Hd на z1), стойки над проёмом
            # нет вовсе — там чистый зигзаг Wb (см. чертёж L3, фриз над окном).
            if za > 200.0:
                cap = truss_chord_cap(za, xc, ksp_panel["tracks"])
                if cap is None:
                    # пояса фермы над станцией нет — верхней части стойки нет:
                    # над проёмом работает чистый зигзаг Wb без постов
                    continue
                zb = min(zb, cap)
                if zb - za < 40.0:
                    continue
            add((x, y, tz(za)), (x, y, tz(zb)), "wall_stud")

    for br in sorted(ksp_panel["braces"], key=lambda b: (min(b["z0"], b["z1"]), b["x0"], b["x1"])):
        eza = snap_brace_end_to_track(br["x0"], br["z0"], ksp_panel["tracks"], length_mm)
        ezb = snap_brace_end_to_track(br["x1"], br["z1"], ksp_panel["tracks"], length_mm)
        xa, za, xb, zb = clip_segment_rect(
            br["x0"], eza, br["x1"], ezb, length_mm, height_mm)
        add((tx(xa), y, tz(za)), (tx(xb), y, tz(zb)), "wall_brace")
    return members, {"stud_repairs": repairs, "studs": len(studs),
                     "track_segments": track_segments,
                     "full_tracks": sum(t.get("kind") == "full" for t in ksp_panel["tracks"]),
                     "braces": len(ksp_panel["braces"])}


def build_panel_members_y_sloped(mark, ksp_panel, dims, registration):
    """Детерминированные члены КСП для y-панели с наклонным верхом.

    Вся геометрия строится в чертёжных координатах (s, z), где наклон —
    свойство чертежа; зеркало применяется только при переносе станции в
    модельную ось y. Отметки height_start/height_end — верхняя кромка
    панели у торцов; центровая наклонного трека на полвысоты трека ниже.
    """
    length_mm = float(dims[mark]["length"])
    z0h = float(dims[mark]["height_start"])
    z1h = float(dims[mark]["height_end"])
    y0 = registration["y0"]
    x = registration["x"]
    mirror = registration["mirror"]
    track_half = 19.6  # половина высоты трека C89 по калибровке z_center экстрактора

    def ty(smm):
        ss = length_mm - smm if mirror else smm
        return y0 - ss / 1000.0

    def ztop(smm):
        return z0h + (z1h - z0h) * smm / length_mm

    def tz(zmm):
        return zmm / 1000.0

    members = []

    def add(a, b, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in a),
            "b": tuple(round(v, 3) for v in b),
            "v89": (1.0, -0.0, 0.0),
            "sys": sysname,
            "panel": mark,
        })

    track_segments = 0
    for tr in sorted(ksp_panel["tracks"], key=lambda t: t["z_center"]):
        zc = tz(tr["z_center"])
        if tr.get("kind") == "full":
            runs = [(0.0, length_mm)]
        else:
            runs = tr.get("x_runs_mm") or []
        for xa, xb in runs:
            xa = max(0.0, min(length_mm, float(xa)))
            xb = max(0.0, min(length_mm, float(xb)))
            if xb - xa < 50.0:
                continue
            add((x, ty(xa), zc), (x, ty(xb), zc), "wall_track")
            track_segments += 1

    # Наклонный верхний трек экстрактором не захватывается (только горизонтали),
    # поэтому синтезируется по торцевым отметкам чертежа на полную длину панели.
    add((x, ty(0.0), tz(ztop(0.0) - track_half)),
        (x, ty(length_mm), tz(ztop(length_mm) - track_half)), "wall_track")
    track_segments += 1

    studs, repairs = normalized_stud_centers(ksp_panel, length_mm)
    for xc in studs:
        add((x, ty(xc), 0.0), (x, ty(xc), tz(ztop(xc))), "wall_stud")

    for br in sorted(ksp_panel["braces"], key=lambda b: (min(b["z0"], b["z1"]), b["x0"], b["x1"])):
        eza = snap_brace_end_to_track(br["x0"], br["z0"], ksp_panel["tracks"], length_mm)
        ezb = snap_brace_end_to_track(br["x1"], br["z1"], ksp_panel["tracks"], length_mm)
        xa, za, xb, zb = clip_segment_sloped(
            br["x0"], eza, br["x1"], ezb, length_mm, z0h, z1h)
        add((x, ty(xa), tz(za)), (x, ty(xb), tz(zb)), "wall_brace")
    return members, {"stud_repairs": repairs, "studs": len(studs),
                     "track_segments": track_segments,
                     "full_tracks": sum(t.get("kind") == "full" for t in ksp_panel["tracks"]),
                     "braces": len(ksp_panel["braces"])}


def build_panel_members_diag(mark, ksp_panel, dims, registration, skip_xy=()):
    """Детерминированные члены КСП диагональной панели с наклонным верхом.

    Геометрия строится в чертёжных координатах (s, z); станция переносится
    на ось стены в плане, зеркало применяется при переносе. План-нормаль n —
    направление 89-мм полки профиля (v89).
    """
    length_mm = float(dims[mark]["length"])
    z0h = float(dims[mark]["height_start"])
    z1h = float(dims[mark]["height_end"])
    a = registration["a"]
    u = registration["u"]
    n = registration["n"]
    mirror = registration["mirror"]
    track_half = 19.6

    def place(smm):
        ss = length_mm - smm if mirror else smm
        return (a[0] + u[0] * ss / 1000.0, a[1] + u[1] * ss / 1000.0)

    def ztop(smm):
        return z0h + (z1h - z0h) * smm / length_mm

    def tz(zmm):
        return zmm / 1000.0

    members = []

    def add(pa, pb, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in pa),
            "b": tuple(round(v, 3) for v in pb),
            "v89": (round(n[0], 3), round(n[1], 3), 0.0),
            "sys": sysname,
            "panel": mark,
        })

    track_segments = 0
    for tr in sorted(ksp_panel["tracks"], key=lambda t: t["z_center"]):
        zc = tz(tr["z_center"])
        if tr.get("kind") == "full":
            runs = [(0.0, length_mm)]
        else:
            runs = tr.get("x_runs_mm") or []
        for xa, xb in runs:
            xa = max(0.0, min(length_mm, float(xa)))
            xb = max(0.0, min(length_mm, float(xb)))
            if xb - xa < 50.0:
                continue
            p1, p2 = place(xa), place(xb)
            add((p1[0], p1[1], zc), (p2[0], p2[1], zc), "wall_track")
            track_segments += 1

    # Синтез наклонного верхнего трека по торцевым отметкам чертежа.
    p1, p2 = place(0.0), place(length_mm)
    add((p1[0], p1[1], tz(ztop(0.0) - track_half)),
        (p2[0], p2[1], tz(ztop(length_mm) - track_half)), "wall_track")
    track_segments += 1

    studs, repairs = normalized_stud_centers(ksp_panel, length_mm)
    skipped_cripples = 0
    for xc in studs:
        px = place(xc)
        # Станция, совпадающая с xy сохранённого IFC-cripple, — не полновысотная
        # стойка: экстрактор склеил верхний/нижний cripple проёма в мнимую
        # полную линию. Физическая правда — cripple, он сохраняется из IFC.
        if any(math.hypot(px[0] - q[0], px[1] - q[1]) < 0.015 for q in skip_xy):
            skipped_cripples += 1
            continue
        # проёмы из транскрипции dims: внутри окна стойка — только подоконная
        # часть (см. build_panel_members); z1=верх проёма, выше — решётка Wb
        openings = dims[mark].get("openings", [])
        spans = [(0.0, ztop(xc))]
        for op in openings:
            if op["x0"] + 40 < xc < op["x1"] - 40:
                clipped = []
                for za, zb in spans:
                    if zb <= op["z0"] or za >= op["z1"]:
                        clipped.append((za, zb))
                        continue
                    if za < op["z0"]:
                        clipped.append((za, float(op["z0"])))
                    if zb > op["z1"]:
                        clipped.append((float(op["z1"]), zb))
                spans = clipped
        for za, zb in spans:
            if zb - za < 40.0:
                continue
            # cripple над проёмом не доходит до наклонного верха: по чертежу
            # он заканчивается на нижнем поясе верхней фермы стены (Hd1/Hd3 —
            # частичный трек выше проёма, чей x-run содержит станцию). Выше
            # пояса работает только зигзаг Wb с зубьями на этом же ходу.
            if za > 200.0:
                cap = truss_chord_cap(za, xc, ksp_panel["tracks"])
                if cap is None:
                    # пояса фермы над станцией нет — верхней части стойки нет:
                    # над проёмом работает чистый зигзаг Wb без постов
                    continue
                zb = min(zb, cap)
                if zb - za < 40.0:
                    continue
            add((px[0], px[1], tz(za)), (px[0], px[1], tz(zb)), "wall_stud")

    for br in sorted(ksp_panel["braces"], key=lambda b: (min(b["z0"], b["z1"]), b["x0"], b["x1"])):
        eza = snap_brace_end_to_track(br["x0"], br["z0"], ksp_panel["tracks"], length_mm)
        ezb = snap_brace_end_to_track(br["x1"], br["z1"], ksp_panel["tracks"], length_mm)
        xa, za, xb, zb = clip_segment_sloped(
            br["x0"], eza, br["x1"], ezb, length_mm, z0h, z1h)
        p1, p2 = place(xa), place(xb)
        add((p1[0], p1[1], tz(za)), (p2[0], p2[1], tz(zb)), "wall_brace")
    return members, {"stud_repairs": repairs, "studs": len(studs) - skipped_cripples,
                     "skipped_cripple_stations": skipped_cripples,
                     "track_segments": track_segments,
                     "full_tracks": sum(t.get("kind") == "full" for t in ksp_panel["tracks"]),
                     "braces": len(ksp_panel["braces"])}


def build_roof_panel_members_dims(mark, dims, reg):
    """Панель по транскрибированной размерной цепочке КСП: стойки от нижнего
    трека до НАКЛОННОГО верхнего (трапеция), ряды горизонтальны во всю ширину,
    раскосы стык-в-стык ('top' = наклонный трек в этой станции)."""
    width_mm = dims["width_mm"]
    chord = dict(dims["top_chord"])
    chord["width"] = width_mm
    members = []

    def add(pa, pb, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in pa),
            "b": tuple(round(v, 3) for v in pb),
            "v89": (0.0, round(-SINA, 4), round(-COSA, 4)),
            "sys": sysname,
            "panel": mark,
        })

    nseg = 0
    op = dims.get("opening")
    # нижний трек и ноггины: горизонтальные ряды во всю ширину; ряд,
    # попадающий в вертикальный диапазон проёма, прерывается — идёт двумя
    # хвостами по сторонам проёма
    rows = ([0.0] if dims.get("bottom_track") else []) + list(dims["rows_mm"])
    for zc in rows:
        if op and op["z_sill"] < zc < op["z_header"]:
            runs = [(0.0, float(op["xa"])), (float(op["xb"]), width_mm)]
        else:
            runs = [(0.0, width_mm)]
        for xa, xb in runs:
            if xb - xa < 30.0:
                continue
            pa, pb = place_member(xa, zc, xb, zc, reg)
            add(pa, pb, "roof_track")
            nseg += 1
    # верхний наклонный трек: сегменты между соседними станциями
    st = sorted(dims["studs_mm"])
    for xa, xb in zip(st, st[1:]):
        if xb - xa < 30.0:
            continue
        pa, pb = place_member(xa, chord_z(xa, chord), xb, chord_z(xb, chord), reg)
        add(pa, pb, "roof_track")
        nseg += 1
    # стойки: от нижнего трека до наклонного верхнего в своей станции;
    # стойка внутри горизонтального диапазона проёма прерывается —
    # нижний огрызок до sill и верхний от header до трека
    for xc in dims["studs_mm"]:
        ztop = chord_z(xc, chord)
        if op and op["xa"] + 45.0 < xc < op["xb"] - 45.0:
            for za, zb in ((0.0, float(op["z_sill"])), (float(op["z_header"]), ztop)):
                if zb - za < 30.0:
                    continue
                pa, pb = place_member(xc, za, xc, zb, reg)
                add(pa, pb, "roof_stud")
        else:
            pa, pb = place_member(xc, 0.0, xc, ztop, reg)
            add(pa, pb, "roof_stud")
    # раскосы: координаты стыков, 'top' — наклонный трек в этой станции
    nbr = 0
    for xa, za, xb, zb in dims["braces"]:
        za = chord_z(xa, chord) if za == "top" else float(za)
        zb = chord_z(xb, chord) if zb == "top" else float(zb)
        pa, pb = place_member(float(xa), za, float(xb), zb, reg)
        add(pa, pb, "roof_brace")
        nbr += 1
    # световой проём: обвязка горизонтальными членами (sill/header).
    # ряды по чертежу идут сплошными — не прерываются.
    if op:
        for zc in (op["z_sill"], op["z_header"]):
            pa, pb = place_member(float(op["xa"]), float(zc), float(op["xb"]), float(zc), reg)
            add(pa, pb, "roof_track")
            nseg += 1
    return members, {"track_segments": nseg, "studs": len(dims["studs_mm"]),
                     "braces": nbr}


def build_roof_panel_members(mark, ksp_panel, reg, dims=None):
    """Детерминированные члены панели: треки/ноггины по рядам, стойки
    down-slope по станциям, раскосы. Все в наклонной плоскости."""
    if dims:
        return build_roof_panel_members_dims(mark, dims, reg)
    width_mm = reg["width_mm"]
    members = []

    def add(pa, pb, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in pa),
            "b": tuple(round(v, 3) for v in pb),
            "v89": (0.0, round(-SINA, 4), round(-COSA, 4)),
            "sys": sysname,
            "panel": mark,
        })

    # треки/ноггины: горизонтальные ряды панели
    nseg = 0
    for tr in sorted(ksp_panel["tracks"], key=lambda t: t["z_center"]):
        zc = tr["z_center"]
        if tr.get("kind") == "full":
            runs = [(0.0, width_mm)]
        else:
            runs = tr.get("x_runs_mm") or []
        for xa, xb in runs:
            xa = max(0.0, min(width_mm, float(xa)))
            xb = max(0.0, min(width_mm, float(xb)))
            if xb - xa < 50.0:
                continue
            pa, pb = place_member(xa, zc, xb, zc, reg)
            add(pa, pb, "roof_track")
            nseg += 1

    # стойки down-slope: от нижнего трека z0 до верха панели
    ztop = reg["length_mm"]
    for xc in ksp_panel["studs_x_mm"]:
        pa, pb = place_member(xc, 0.0, xc, ztop, reg)
        add(pa, pb, "roof_stud")

    # раскосы: как есть в чертёжных координатах, клип по рамке панели
    for br in sorted(ksp_panel["braces"], key=lambda b: (min(b["z0"], b["z1"]), b["x0"], b["x1"])):
        xa, za, xb, zb = br["x0"], br["z0"], br["x1"], br["z1"]
        # клип по прямоугольнику панели (0..width, 0..length)
        pts = []
        for xs, zs in ((xa, za), (xb, zb)):
            xs = max(0.0, min(width_mm, xs))
            zs = max(0.0, min(ztop, zs))
            pts.append((xs, zs))
        pa, pb = place_member(pts[0][0], pts[0][1], pts[1][0], pts[1][1], reg)
        add(pa, pb, "roof_brace")
    return members, {"track_segments": nseg, "studs": len(ksp_panel["studs_x_mm"]),
                     "braces": len(ksp_panel["braces"])}


def build_ceiling_panel_members(mark, dims):
    zone = dims["zone"]
    width_mm = dims["width_mm"]
    length_mm = dims["top_chord"]["z0"]
    members = []

    def add(pa, pb, sysname):
        members.append({
            "a": tuple(round(v, 3) for v in pa),
            "b": tuple(round(v, 3) for v in pb),
            "v89": (0.0, 0.0, 1.0),
            "sys": sysname,
            "panel": mark,
        })

    nseg = 0
    op = dims.get("opening")
    rows = ([0.0] if dims.get("bottom_track") else []) + list(dims["rows_mm"]) + [length_mm]
    for zc in rows:
        # ряд в вертикальном диапазоне проёма прерывается хвостами по сторонам
        if op and op["z_sill"] < zc < op["z_header"]:
            runs = [(0.0, float(op["xa"])), (float(op["xb"]), width_mm)]
        else:
            runs = [(0.0, width_mm)]
        for xa, xb in runs:
            if xb - xa < 30.0:
                continue
            add(place(xa, zc, zone), place(xb, zc, zone), "roof_track")
            nseg += 1
    for xc in dims["studs_mm"]:
        # стойка внутри проёма прерывается: низ до sill, верх от header
        if op and op["xa"] + 45.0 < xc < op["xb"] - 45.0:
            for za, zb in ((0.0, float(op["z_sill"])), (float(op["z_header"]), length_mm)):
                if zb - za < 30.0:
                    continue
                add(place(xc, za, zone), place(xc, zb, zone), "roof_stud")
        else:
            add(place(xc, 0.0, zone), place(xc, length_mm, zone), "roof_stud")
    nbr = 0
    for xa, za, xb, zb in dims["braces"]:
        add(place(float(xa), float(za), zone), place(float(xb), float(zb), zone), "roof_brace")
        nbr += 1
    if op:
        for zc in (op["z_sill"], op["z_header"]):
            add(place(float(op["xa"]), float(zc), zone), place(float(op["xb"]), float(zc), zone), "roof_track")
            nseg += 1
    return members, {"track_segments": nseg, "studs": len(dims["studs_mm"]), "braces": nbr}


def build_hn1(dims, reg):
    """Члены HN1 в координатах здания. Локальная ось p (мм) — от
    северного торца габарита фермы на юг; пояса 0..2680, решётка
    смещена на +21.5 от осевой транскрипции. Затем жёсткий разворот
    в плане вокруг северного торца."""
    x = PIVOT[0]  # ось у северного торца — в точке поворота, не в центре IFC
    zbot = reg["z_bot"]
    ztop = zbot + dims["chord_cl_mm"] / 1000.0
    span = dims["endpost_span_mm"]

    def yat(p_overall_mm):
        return round(Y_NORTH - p_overall_mm / 1000.0, 4)

    members = []

    def add(pa, za, pb, zb, sysname):
        ax, ay = _rot(x, yat(pa))
        bx, by = _rot(x, yat(pb))
        members.append({
            "a": (ax, ay, round(za, 3)),
            "b": (bx, by, round(zb, 3)),
            "v89": V89,
            "sys": sysname,
            "truss": "HN1",
        })

    # пояса — полный габарит 2680
    add(0.0, zbot, 2680.0, zbot, "floor_chord")
    add(0.0, ztop, 2680.0, ztop, "floor_chord")
    # вертикали: концевые + средняя, в габаритных координатах
    for xv in dims["verticals_mm"]:
        add(xv + END_OVH, zbot, xv + END_OVH, ztop, "floor_web")
    # раскосы: узлы транскрипции + свес
    for w in dims["webs"]:
        add(w["top"] + END_OVH, ztop, w["bot"] + END_OVH, zbot, "floor_web")
    return members

def _dist(a, b):
    return math.dist(a, b)


def generate_wall_members(lattice_legacy, panels_data, dims, regs, marks):
    """Стеновые панели L1-16: билдеры по seeded-регистрациям.
    lattice_legacy — snapshotted cripple-стойки с panel-ключами: их xy
    подаются skip_xy в диагональный билдер, а сами они проходят дедуп
    против свежесгенерированных (семантика tools-конвейера)."""
    generated = []
    for mark in marks:
        orientation = dims[mark].get("orientation", "x")
        reg = dict(regs[mark])
        reg["orientation"] = orientation
        legacy_xy = [((m["a"][0] + m["b"][0]) / 2, (m["a"][1] + m["b"][1]) / 2)
                     for m in lattice_legacy if m.get("panel") == mark]
        if orientation == "y":
            mem, _rep = build_panel_members_y_sloped(mark, panels_data[mark], dims, reg)
        elif orientation == "diag":
            mem, _rep = build_panel_members_diag(mark, panels_data[mark], dims, reg,
                                                 skip_xy=legacy_xy)
        else:
            mem, _rep = build_panel_members(mark, panels_data[mark], dims, reg)
        generated += mem
    return generated


def generate_roof_members(panels_data, dims_data, regs, marks):
    """Кровельные панели L201-216: seeded-регистрации + аналитические
    поля (width/length/z0base), трапециевидная коррекция северной кромки
    как в tools-конвейере."""
    generated = []
    order = [m for m in ROW_ODD + ROW_EVEN if m in marks]
    for mark in order:
        dims = dims_data.get(mark)
        reg = dict(regs[mark])
        if dims:
            reg.setdefault("width_mm", dims["width_mm"])
            reg.setdefault("length_mm",
                           max(dims["top_chord"]["z0"], dims["top_chord"]["z1"]))
        plane = PLANE_LO if reg["plane"] == "lo" else PLANE_HI
        reg["z0base"] = roof_z(reg["y0"], plane)
        # Коррекция ошибки исходного BIM: длинные панели средней секции
        # сдвинуты вдоль плоскости до единой северной кромки y 8.01
        if reg["length_mm"] > 5000.0 and reg["y0"] > 8.02:
            reg["y0"] = 8.01
            reg["z0base"] = roof_z(reg["y0"], plane)
        gen, _rep = build_roof_panel_members(mark, panels_data[mark], reg, dims)
        generated += gen
    return generated


def generate_ceiling_members(dims_data):
    generated = []
    for mark in sorted(dims_data):
        gen, _rep = build_ceiling_panel_members(mark, dims_data[mark])
        generated += gen
    return generated


def dedup_legacy(legacy, generated):
    """Cripple-стойки проёмов генерируются из КСП-транскрипции openings;
    legacy на тех же позициях — дубль. Совпадение: x в пределах 60 мм и
    оба z-конца в пределах 100 мм (семантика tools/generate_ksp_frame)."""
    def is_dup(leg):
        lx = (leg["a"][0] + leg["b"][0]) / 2
        lz0, lz1 = sorted((leg["a"][2], leg["b"][2]))
        for g in generated:
            if g.get("sys") != leg.get("sys") or g.get("panel") != leg.get("panel"):
                continue
            gx = (g["a"][0] + g["b"][0]) / 2
            if abs(gx - lx) > 0.06:
                continue
            gz0, gz1 = sorted((g["a"][2], g["b"][2]))
            if abs(lz0 - gz0) < 0.1 and abs(lz1 - gz1) < 0.1:
                return True
        return False
    return [m for m in legacy if not is_dup(m)]


def flatten_lattice(doc):
    """Сгруппированный по фермам снимок решётки пола → плоский list членов
    с ключом truss (форма членов конвейера). doc — содержимое
    frame_floor_lattice.json: {"trusses": {"HN2": [members...]}}."""
    out = []
    for truss, members in doc["trusses"].items():
        for m in members:
            out.append({**m, "truss": truss})
    return out


def assemble_inputs(comps):
    """Компонентные документы → inputs для generate_frame_members.

    comps: {"floor/HN55": doc, "walls/L10": doc, ...} — содержимое yaml-файлов
    data/components/. Компонентная модель: каждая ферма/панель — свой файл;
    сборка в плоские входы генераторов — чистая функция, единая для десктопа
    (tools/generate_frame.py) и браузера (liveedit). Порядок lattice —
    по номерам ферм, стабильный для читаемых diff артефакта.
    """
    lattice, cripples, roof_legacy = [], [], []
    panels_v, panel_dims, roof_v, roof_dims, ceiling_dims = {}, {}, {}, {}, {}
    regs_walls, regs_roof = {}, {}
    truss_dims = truss_reg = None

    def floor_key(item):
        return int(item[0].split("/")[1][2:])

    for key, doc in sorted(comps.items(),
                           key=lambda kv: (kv[0].split("/")[0] != "floor",
                                           floor_key(kv) if kv[0].startswith("floor/HN") else 0,
                                           kv[0])):
        sub, mark = key.split("/")
        if sub == "floor":
            for m in doc.get("members") or []:
                lattice.append({**m, "truss": mark})
            if doc.get("registration") is not None:  # HN1 — регенерируемая
                truss_dims = doc.get("catalog")
                truss_reg = doc["registration"]
        elif sub == "walls":
            panels_v[mark] = doc.get("vector")
            panel_dims[mark] = doc.get("dims")
            regs_walls[mark] = doc.get("registration")
            cripples += [dict(m) for m in doc.get("cripples") or []]
        elif sub == "roof":
            if mark == "legacy_chord":
                roof_legacy += [dict(m) for m in doc.get("members") or []]
            else:
                roof_v[mark] = doc.get("vector")
                roof_dims[mark] = doc.get("dims")
                regs_roof[mark] = doc.get("registration")
        elif sub == "ceilings":
            ceiling_dims[mark] = doc.get("dims")
    return {
        "lattice": lattice,
        "cripples": cripples,
        "roof_legacy": roof_legacy,
        "panels_v": panels_v,
        "panel_dims": panel_dims,
        "roof_v": roof_v,
        "roof_dims": roof_dims,
        "ceiling_dims": ceiling_dims,
        "registrations": {"walls": regs_walls, "roof": regs_roof},
        "truss_dims": truss_dims,
        "truss_reg": truss_reg,
    }


def generate_component_members(comp_key, doc):
    """Члены ОДНОГО компонента — точечная компиляция в браузере: правка
    floor/HN55.yaml пересобирает только truss-HN55 за миллисекунды,
    а не весь каркас. Компоненты независимы: cripple-дедуп стеновой
    панели замкнут на её собственные cripples, коррекции кровли — на
    её регистрацию. Та же семантика, что у полной сборки
    generate_frame_members, — расширенная единица той же логики.
    """
    sub, mark = comp_key.split("/")
    if sub == "floor":
        if doc.get("registration") is not None:  # HN1 — регенерируемая
            return build_hn1(doc["catalog"], doc["registration"])
        return [{**m, "truss": mark} for m in doc.get("members") or []]
    if sub == "walls":
        legacy = [dict(m) for m in doc.get("cripples") or []]
        gen = generate_wall_members(
            legacy, {mark: doc.get("vector")}, {mark: doc.get("dims")},
            {mark: doc.get("registration")}, [mark])
        preserved = dedup_legacy(legacy, gen)
        return preserved + gen
    if sub == "roof":
        if mark == "legacy_chord":
            return [dict(m) for m in doc.get("members") or []]
        return generate_roof_members(
            {mark: doc.get("vector")}, {mark: doc.get("dims")},
            {mark: doc.get("registration")}, [mark])
    if sub == "ceilings":
        return generate_ceiling_members({mark: doc.get("dims")})
    raise ValueError(f"unknown component {comp_key}")


def generate_frame_members(inputs):
    """Полный членный состав каркаса из data-входов.

    inputs: dict с ключами lattice (floor-члены снимка, плоские с truss),
    cripples (IFC-стойки проёмов, panel-keyed), roof_legacy (одиночные
    пояса кровли), panels_v, panel_dims, roof_v, roof_dims, ceiling_dims,
    registrations, truss_dims (HN1), truss_reg (HN1). Возвращает list
    членов: решётка пола + HN1 + cripple-legacy + стены/кровля/потолки.
    Порядок — канонический конвейерный; равенство состояний проверяется
    мультимножеством.
    """
    base = [dict(m) for m in inputs["lattice"]]
    base += [dict(m) for m in inputs["roof_legacy"]]
    legacy = [dict(m) for m in inputs["cripples"]]

    hn1 = build_hn1(inputs["truss_dims"], inputs["truss_reg"])
    walls = generate_wall_members(
        legacy, inputs["panels_v"], inputs["panel_dims"],
        inputs["registrations"]["walls"],
        [f"L{i}" for i in range(1, 17)])
    roof = generate_roof_members(
        inputs["roof_v"], inputs["roof_dims"],
        inputs["registrations"]["roof"],
        [f"L2{i:02d}" for i in range(1, 17)])
    ceiling = generate_ceiling_members(inputs["ceiling_dims"])

    generated = walls + roof + ceiling
    preserved = dedup_legacy(legacy, generated)
    return base + hn1 + preserved + generated


def frame_meta(members):
    """Статистика подсистем для meta артефакта."""
    subsystems = {}
    total = 0.0
    for m in members:
        ln = _dist(m["a"], m["b"])
        total += ln
        ent = subsystems.setdefault(m.get("sys", "frame"), {"count": 0, "length_m": 0.0})
        ent["count"] += 1
        ent["length_m"] += ln
    for ent in subsystems.values():
        ent["length_m"] = round(ent["length_m"], 2)
    return {"subsystems": dict(sorted(subsystems.items())),
            "total_length_m": round(total, 2)}
