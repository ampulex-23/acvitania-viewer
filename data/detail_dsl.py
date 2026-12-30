"""detail_dsl — читаемый конструктивный слой для рецептов деталей.

Цель — семантика OpenSCAD («рецепт = чистая композиция примитивов»)
на переносимом питоне: тот же файл исполняется на десктопе и в браузере
(Pyodide), результат интроспектируем — меш можно измерить, разметить,
проверить тестом. Зависимости только numpy + trimesh (+ shapely для
extrude). Все размеры в метрах, детерминировано.

Стиль — как в SCAD: примитив стоит угловой точкой в начале координат,
композиция цепочками копий (ничего не мутируется на месте):

    пост = cube(post, post, top_h).at(x, y, 0)
    полок = union(
        [cube(post, post, z_top).at(x, y, 0) for x, y in углы]
        + список_реек,
    )

Ограничение честно: булевы операции не предоставляются — trimesh-boolean
капризен, а вся наша практика деталей аддитивная или аналитическая
(вырезы строятся точной конструкцией, не вычитанием). union() здесь —
конкатенация частей в один меш: пересекающиеся части не сшиваются, как и
в экспортированном STL из OpenSCAD.
"""
import math

import numpy as np
import trimesh
import trimesh.creation

__all__ = ['Part', 'cube', 'cyl', 'extrude', 'union', 'tomesh']


class Part:
    """Тонкая обёртка trimesh.Trimesh с цепочечными преобразованиями.
    Каждая операция возвращает НОВЫЙ Part — исходный не меняется,
    рецепт остаётся чистой композицией."""

    def __init__(self, mesh):
        self.mesh = mesh

    def copy(self):
        return Part(self.mesh.copy())

    def at(self, x=0.0, y=0.0, z=0.0):
        """Перенос: .at(x, y, z) или .at([x, y, z])."""
        if hasattr(x, '__len__'):
            x, y, z = x
        m = self.mesh.copy()
        m.apply_translation([float(x), float(y), float(z)])
        return Part(m)

    def rx(self, deg, origin=(0, 0, 0)):
        return self._rot([1, 0, 0], deg, origin)

    def ry(self, deg, origin=(0, 0, 0)):
        return self._rot([0, 1, 0], deg, origin)

    def rz(self, deg, origin=(0, 0, 0)):
        return self._rot([0, 0, 1], deg, origin)

    def _rot(self, axis, deg, origin):
        m = self.mesh.copy()
        m.apply_transform(
            trimesh.transformations.rotation_matrix(
                math.radians(deg), axis, origin))
        return Part(m)

    # интроспекция — то, чего SCAD не даст: рецепт можно измерять
    @property
    def bounds(self):
        return self.mesh.bounds

    @property
    def zmax(self):
        return float(self.mesh.bounds[1][2])

    @property
    def zmin(self):
        return float(self.mesh.bounds[0][2])


def tomesh(p):
    """Part или голый trimesh — к trimesh (для сборки в сцену/GLB)."""
    return p.mesh if isinstance(p, Part) else p


def cube(x, y=None, z=None):
    """Параллелепипед угловой точкой в (0,0,0) — как cube([x,y,z])
    в SCAD (center=false). cube(s) — куб со стороной s."""
    if y is None and z is None and hasattr(x, '__len__'):
        x, y, z = x
    elif y is None and z is None:
        x = y = z = float(x)
    ex, ey, ez = float(x), float(y), float(z)
    m = trimesh.creation.box(extents=[ex, ey, ez])
    m.apply_translation([ex / 2, ey / 2, ez / 2])
    return Part(m)


def cyl(d=None, r=None, h=1.0, sections=48):
    """Цилиндр вдоль +Z, ось в (0,0), основание на z=0 — как cylinder()
    в SCAD (center=false)."""
    rad = float(r) if r is not None else float(d) / 2
    m = trimesh.creation.cylinder(radius=rad, height=float(h),
                                  sections=sections)
    m.apply_translation([0, 0, float(h) / 2])
    return Part(m)


def extrude(poly, h):
    """Вытяжка shapely-полигона (с отверстиями) на высоту h от z=0."""
    m = trimesh.creation.extrude_polygon(poly, height=float(h))
    return Part(m)


def union(*parts):
    """Конкатенация частей в один меш. Принимает Part/Trimesh/списки
    в любой вложенности: union(a, [b, c], d)."""
    flat = []

    def walk(p):
        if isinstance(p, (list, tuple)):
            for q in p:
                walk(q)
        elif p is not None:
            flat.append(tomesh(p))

    for p in parts:
        walk(p)
    if len(flat) == 1:
        return Part(flat[0].copy())
    return Part(trimesh.util.concatenate(flat))
