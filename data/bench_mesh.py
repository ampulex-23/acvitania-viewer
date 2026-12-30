"""bench_mesh — банный полок: двухъярусная реечная полка на стойках,
верхний лежачий ярус и нижний сидячий. Порт src/building/scad/
sauna_bench.scad на переносимый питон (compiler/detail_dsl) — рецепт
исполняется и на десктопе, и в браузере, результат интроспектируем.

Локальная СК: SW-угол footprint'а в (0,0,0), +X вдоль w, +Y вдоль h,
+Z вверх; z=0 — отметка пола парной. Рейки — вдоль длинной оси
footprint'а. Все размеры в метрах, детерминировано.

spec-ключи (метры): len — габарит по X, width — габарит по Y,
top_h — высота верхнего яруса, low_h — высота нижнего яруса;
необязательные: post (сечение стоек/лаг), slat_t/slat_w/slat_gap
(рейки), inset (отступ стоек от кромок).
"""
import sys
from math import floor

sys.path.insert(0, '.')
try:
    from compiler.detail_dsl import Part, cube, union
except ImportError:  # pyodide: detail_dsl уже в общем неймспейсе
    pass

DEFAULTS = dict(len=0.9, width=1.9, top_h=0.92, low_h=0.45,
                post=0.055, slat_t=0.032, slat_w=0.075,
                slat_gap=0.030, inset=0.06)


def build_bench(spec=None, **over):
    """Меш полка целиком (union частей). spec — dict параметров,
    поверх можно переопределить kwargs."""
    p = dict(DEFAULTS)
    if spec:
        p.update(spec)
    p.update(over)
    len_, width = p['len'], p['width']
    top_h, low_h = p['top_h'], p['low_h']
    post, slat_t = p['post'], p['slat_t']
    slat_w, slat_gap, inset = p['slat_w'], p['slat_gap'], p['inset']

    # рейки вдоль длинной оси: len>=width — вдоль X, иначе вдоль Y
    along_x = len_ >= width
    long_l = max(len_, width)
    short_l = min(len_, width)

    def slats(z):
        """реечный настил на отметке z: доски slat_w с просветом slat_gap"""
        pitch = slat_w + slat_gap
        n = max(1, floor((short_l + slat_gap) / pitch))
        s = (short_l - n * slat_w) / max(1, n - 1)  # шаг подгонки
        for i in range(n):
            if along_x:
                yield cube(len_, slat_w, slat_t).at(0, i * (slat_w + s), z)
            else:
                yield cube(slat_w, width, slat_t).at(i * (slat_w + s), 0, z)

    def tier(z):
        """две продольные лаги под настилом + рейки"""
        lagers = []
        if along_x:
            for y in (inset, width - inset - post):
                lagers.append(cube(len_, post, post).at(0, y, z - post))
        else:
            for x in (inset, len_ - inset - post):
                lagers.append(cube(post, width, post).at(x, 0, z - post))
        return lagers + list(slats(z - slat_t))

    # стойки по углам; при длине >1.4 — ещё стойка посередине
    # длинной оси (по обеим коротким сторонам)
    mid = long_l > 1.4
    if along_x and mid:
        px = [inset, (len_ - post) / 2, len_ - inset - post]
    else:
        px = [inset, len_ - inset - post]
    if not along_x and mid:
        py = [inset, (width - post) / 2, width - inset - post]
    else:
        py = [inset, width - inset - post]
    posts = [cube(post, post, top_h - slat_t).at(x, y, 0)
             for x in px for y in py]

    return union(posts, tier(top_h), tier(low_h))


if __name__ == '__main__':
    m = build_bench().mesh
    print('bench: verts', len(m.vertices), 'faces', len(m.faces),
          'bbox', m.bounds.round(4).tolist())
