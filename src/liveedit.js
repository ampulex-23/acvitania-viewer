// Live-редактор исходников модели: спеки/данные → компиляция реальным
// кодом репы в Pyodide (CPython/wasm) → горячая подмена мешей в основной
// сцене. Правки эфемерны — репозиторий не изменяется; это предпросмотр
// «что если». Первая активация тянет Pyodide+trimesh с CDN (~10 c),
// дальше пересборка — сотни миллисекунд.
//
// АРХИТЕКТУРА — реестр документов (REGISTRY): редактор ориентируется
// по ФАЙЛАМ-исходникам, а не по дереву сцены. Файл — первичная сущность
// навигации: не всякий рецепт имеет объект в сцене (wall_sandwich.json),
// и не всякий объект сцены выбирается из дерева. Связь со сценой —
// secondary: клик по ноде лишь подхватывает нужный файл/фрагмент.
//
// Несколько файлов могут принадлежать одному compile-unit'у (три json
// сети К1 компилируются вместе — ствол зависит и от колодца, и от
// точки вывода): правка любого пересобирает юнит целиком, память
// правок хранится per-file.
//
// Триангуляция полигонов с отверстиями — FFI-мост к JS earcut
// (vendor/earcut.mjs): C-движков trimesh в Pyodide нет.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import earcut from '../vendor/earcut.mjs';
import { state, on, notify, select } from './state.js';

// earcut-мост: питон зовёт через pyodide FFI
window.earcut_bridge = (flat, holes) =>
  earcut(Array.from(flat), holes ? Array.from(holes) : [], 2);

const PYBOOT = `
import numpy as np
import trimesh
import trimesh.creation

def _triangulate_polygon_js(polygon, force_vertices=False, engine=None, **kw):
    import js
    if polygon is None or polygon.is_empty:
        return [], []
    rings = [np.array(polygon.exterior.coords)]
    rings.extend(np.array(i.coords) for i in polygon.interiors)
    flat, hole_idx, verts = [], [], []
    count = 0
    for ri, r in enumerate(rings):
        pts = r[:-1] if len(r) > 1 and np.allclose(r[0], r[-1]) else r
        if ri > 0:
            hole_idx.append(count)
        count += len(pts)
        for xy in pts:
            flat.extend((float(xy[0]), float(xy[1])))
            verts.append((float(xy[0]), float(xy[1])))
    idx = list(js.earcut_bridge(flat, hole_idx))
    faces = np.array(idx, dtype=np.int64).reshape((-1, 3))
    return np.array(verts, dtype=np.float64), faces

trimesh.creation.triangulate_polygon = _triangulate_polygon_js

# shim mapbox_earcut поверх того же JS earcut (C-расширения в Pyodide
# нет): frame_mesh импортирует его для торцов C-профилей. Алгоритм
# тот же, что у C-биндинга — триангуляция идентична десктопной
import sys as _sys, types as _types
_mec = _types.ModuleType('mapbox_earcut')
def _triangulate_float64(ring, ends):
    import js
    import numpy as _np
    flat = [float(v) for v in ring.flatten()]
    ends_l = [int(e) for e in ends]
    holes = ends_l[:-1] if len(ends_l) > 1 else []
    idx = list(js.earcut_bridge(flat, holes))
    return _np.array(idx, dtype=_np.uint32)
_mec.triangulate_float64 = _triangulate_float64
_sys.modules['mapbox_earcut'] = _mec
`;

// --- компиляция сэндвич-панели: фрагмент wall_sandwich.json ---
const PYBUILD_SANDWICH = `
import yaml as _yaml
import time as _time
_t = _time.time()
spec = _yaml.safe_load(YAML_TEXT)
meshes = build_sandwich_layers(spec, LAYERS, FRAME_DEPTH, float(ZCL),
                               zones_spec=ZONES,
                               stud_us=spec.get('studs_u'))
sc = trimesh.Scene()
for key, m in meshes.items():
    sc.add_geometry(m, geom_name=key)
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(m.faces) for m in meshes.values())
_nodes = sorted(meshes.keys())
`;

// --- компиляция сети К1 целиком: три json — один юнит ---
const PYBUILD_K1 = `
import json as _json
import time as _time
_t = _time.time()
kb = _json.loads(K1_BRANCHES)
kw = _json.loads(K1_WELLS)
vk = _json.loads(VK_FIXTURES)
fx_g, fx_p = build_vk_fixtures(vk)
w_g, w_p = build_k1_wells(kw)
wells_by_id = {w['id']: w for w in kw['wells']}
fx_by_id = {f['id']: f for f in vk['fixtures']}
n_g, n_p, n_app = build_k1_network(kb, wells_by_id, fx_by_id)
nodes = {}
for src in (fx_g, w_g, n_g):
    for node, meshes in src.items():
        nodes.setdefault(node, []).extend(meshes)
sc = trimesh.Scene()
for node, meshes in nodes.items():
    for i, m in enumerate(meshes):
        sc.add_geometry(m, geom_name=f'{node}~m{i}')
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(m.faces) for ms_ in nodes.values() for m in ms_)
_nodes = sorted(nodes.keys())
_parts = _json.dumps({k: {'grp': v.get('grp'), 'label': v.get('label')}
                      for src in (fx_p, w_p, n_p) for k, v in src.items()},
                     ensure_ascii=False)
`;

// --- компиляция окон / дверей: json-размещения → компаундные меши ---
const PYBUILD_WINDOWS = `
import json as _json
import time as _time
_t = _time.time()
wins = _json.loads(WINDOWS_TEXT)
sc = trimesh.Scene()
nodes = []
for win in wins:
    sc.add_geometry(build_window_mesh(win), geom_name=f"window-{win['id']}")
    nodes.append(f"window-{win['id']}")
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(g.faces) for g in sc.geometry.values())
_nodes = sorted(nodes)
`;

const PYBUILD_DOORS = `
import json as _json
import time as _time
_t = _time.time()
doors = _json.loads(DOORS_TEXT)
sc = trimesh.Scene()
nodes = []
for door in doors:
    if door.get('type') == 'interior':
        dm = build_interior_door_mesh(door)
    else:
        dm = build_door_mesh(door)
    sc.add_geometry(dm, geom_name=f"door-{door['id']}")
    nodes.append(f"door-{door['id']}")
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(g.faces) for g in sc.geometry.values())
_nodes = sorted(nodes)
`;

// --- компиляция купелей: pools.json → чаши-бочки ---
// z_bottom — верхний пояс фермы пола (0.0605 + clearance здания)
const PYBUILD_POOLS = `
import json as _json
import time as _time
import copy as _copy
_t = _time.time()
pdata = _json.loads(POOLS_TEXT)
from trimesh.visual.material import PBRMaterial as _PBRp
wood_dark = _copy.copy(_plank_material())
wood_dark.baseColorFactor = [0.72, 0.60, 0.50, 1.0]
mats = {
    "wood": wood_dark,
    "steel": _PBRp(baseColorFactor=[0.62, 0.64, 0.66, 1.0],
                   metallicFactor=0.9, roughnessFactor=0.35),
    "water_cold": _PBRp(baseColorFactor=[0.35, 0.65, 0.85, 0.72],
                        metallicFactor=0.0, roughnessFactor=0.08),
    "water_hot": _PBRp(baseColorFactor=[0.20, 0.50, 0.62, 0.78],
                       metallicFactor=0.0, roughnessFactor=0.08),
    "pp": _PBRp(baseColorFactor=[0.16, 0.55, 0.86, 1.0],
                metallicFactor=0.0, roughnessFactor=0.35),
    "abs": _PBRp(baseColorFactor=[0.92, 0.93, 0.94, 1.0],
                 metallicFactor=0.0, roughnessFactor=0.4),
}
z_bottom = 0.0605 + float(ZCL)
sc = trimesh.Scene()
nodes = []
for pool in pdata["pools"]:
    gid = f"pool-{pool['id']}"
    for suffix, mesh, matkey, prof in build_pool(pool, z_bottom):
        mesh.visual.material = mats[matkey]
        sc.add_geometry(mesh, geom_name=f"{gid}~{suffix}")
    nodes.append(gid)
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(g.faces) for g in sc.geometry.values())
_nodes = sorted(nodes)
`;

// --- компиляция перегородок: interior_walls.json → слои пирога ---
const PYBUILD_PARTITIONS = `
import json as _json
import time as _time
_t = _time.time()
doc = _json.loads(IW_TEXT)
meshes = build_interior_partitions(doc, float(ZCL))
sc = trimesh.Scene()
nodes = []
for node, (ipan, lkey, mesh) in meshes.items():
    sc.add_geometry(mesh, geom_name=node)
    nodes.append(node)
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(g.faces) for g in sc.geometry.values())
_nodes = sorted(nodes)
`;

// --- компиляция каркаса КСП: транскрипции/регистрации/решётка → члены →
// фермы/панели/кровля. Генерация — compiler/frame_gen.py, то же ядро,
// что у десктопного конвейера tools/generate_frame.py ---
const PYBUILD_KSPFRAME = `
import json as _json
import yaml as _yaml
import time as _time
_t = _time.time()
payload = _json.loads(COMPS_JSON)  # {compKey: yamlText}
try:
    _cache = COMPS_CACHE
except NameError:
    COMPS_CACHE = {}
    _cache = COMPS_CACHE
docs = {}
for _k, _txt in payload.items():
    _ent = _cache.get(_k)
    if _ent and _ent[0] == _txt:
        docs[_k] = _ent[1]
    else:
        _doc = _yaml.safe_load(_txt)
        _cache[_k] = (_txt, _doc)
        docs[_k] = _doc
inputs = assemble_inputs(docs)
members = generate_frame_members(inputs)
doc = {'frame': {'meta': {}, 'members': members}}
nodes = build_frame_nodes(doc, float(ZCL))
sc = trimesh.Scene()
for node, m in nodes.items():
    sc.add_geometry(m, geom_name=node)
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(m.faces) for m in nodes.values())
_nodes = sorted(nodes.keys())
`;

// точечная компиляция одного компонента каркаса: правка HN55.yaml
// пересобирает только truss-HN55 (миллисекунды), не весь каркас
const PYBUILD_KSPCOMP = `
import yaml as _yaml
import time as _time
_t = _time.time()
docc = _yaml.safe_load(COMP_YAML)
members = generate_component_members(COMP_KEY, docc)
doc = {'frame': {'meta': {}, 'members': members}}
nodes = build_frame_nodes(doc, float(ZCL))
sc = trimesh.Scene()
for node, m in nodes.items():
    sc.add_geometry(m, geom_name=node)
glb = sc.export(file_type='glb')
_ms = round((_time.time() - _t) * 1000)
_nf = sum(len(m.faces) for m in nodes.values())
_nodes = sorted(nodes.keys())
`;

// ---------------------------------------------------------------- реестр
// file — первичная навигация; unit — compile-unit (пересобирается целиком
// при правке любого своего файла); nodeRe — какие ноды сцены подхватывают
// этот файл при клике в дереве/сцене.
// Компоненты каркаса — динамически из components/index.json: каждая
// ферма/панель — свой yaml-файл, клик по ноде открывает её файл.
let COMP_MANIFEST = null;

async function loadManifest() {
  if (COMP_MANIFEST) return COMP_MANIFEST;
  const r = await fetch('./data/components/index.json', { cache: 'no-store' });
  COMP_MANIFEST = await r.json();
  const sub_title = { floor: 'пол', walls: 'стена', roof: 'кровля', ceilings: 'потолок' };
  const sub_group = { floor: 'каркас · фермы пола', walls: 'каркас · стены',
                      roof: 'каркас · кровля', ceilings: 'каркас · потолки парной' };
  for (const sub of ['floor', 'walls', 'roof', 'ceilings']) {
    for (const mark of COMP_MANIFEST[sub]) {
      let nodeRe = null;
      if (sub === 'floor') nodeRe = new RegExp(`^truss-${mark}$`);
      else if (sub === 'walls') nodeRe = new RegExp(`^wall-${mark}$`);
      else if (sub === 'ceilings') nodeRe = new RegExp(`^ceiling-${mark}$`);
      else if (sub === 'roof') nodeRe = mark === 'legacy_chord'
        ? /^frame_member-/ : new RegExp(`^roof-${mark}$`);
      REGISTRY.push({
        unit: 'kspframe',
        compKey: `${sub}/${mark}`,
        file: `components/${sub}/${mark}.yaml`,
        title: `${mark} · ${sub_title[sub]}`,
        lang: 'yaml',
        group: sub_group[sub],
        nodeRe,
      });
    }
  }
  return COMP_MANIFEST;
}

const REGISTRY = [
  {
    unit: 'sandwich',
    file: 'wall_sandwich.json',
    title: 'сендвич стен',
    lang: 'yaml',
    fragments: 'panels',
    group: 'сендвич стен',
    nodeRe: /^sandwich-([A-Z0-9]+)-/,
  },
  {
    unit: 'windows',
    file: 'windows_world.json',
    group: 'проёмы',
    title: 'Окна · размещения',
    lang: 'json',
    nodeRe: /^window-/,
  },
  {
    unit: 'doors',
    file: 'doors_world.json',
    group: 'проёмы',
    title: 'Двери · размещения',
    lang: 'json',
    nodeRe: /^door-/,
  },
  {
    unit: 'partitions',
    file: 'interior_walls.json',
    group: 'интерьер',
    title: 'Перегородки · пирог',
    lang: 'json',
    nodeRe: /^partition-/,
  },
  {
    unit: 'pools',
    file: 'pools.json',
    group: 'интерьер',
    title: 'Купели террас',
    lang: 'json',
    nodeRe: /^pool-/,
  },
  {
    unit: 'k1',
    file: 'k1_branches.json',
    group: 'сети ВК/К1',
    title: 'К1 · стволы и врезки',
    lang: 'json',
    nodeRe: /^k1-(main|cleanout)-/,
  },
  {
    unit: 'k1',
    file: 'k1_wells.json',
    group: 'сети ВК/К1',
    title: 'К1 · колодцы',
    lang: 'json',
    nodeRe: /^k1-well-/,
  },
  {
    unit: 'k1',
    file: 'vk_fixtures.json',
    group: 'сети ВК/К1',
    title: 'ВК/К1 · выводы',
    lang: 'json',
    nodeRe: /^vk-/,
  },
  {
    unit: 'pools',
    file: 'pool_mesh.py',
    group: 'рецепты',
    title: 'рецепт · купели',
    lang: 'python',
  },
  {
    unit: 'sandwich',
    file: 'sandwich_mesh.py',
    group: 'рецепты',
    title: 'рецепт · сэндвич стен',
    lang: 'python',
  },
  {
    unit: 'windows',
    file: 'openings_mesh.py',
    group: 'рецепты',
    title: 'рецепт · окна и двери',
    lang: 'python',
  },
  {
    unit: 'partitions',
    file: 'partitions_mesh.py',
    group: 'рецепты',
    title: 'рецепт · перегородки',
    lang: 'python',
  },
  {
    unit: 'k1',
    file: 'k1_mesh.py',
    group: 'рецепты',
    title: 'рецепт · сети ВК/К1',
    lang: 'python',
  },
  {
    unit: 'kspframe',
    file: 'frame_mesh.py',
    group: 'рецепты',
    title: 'рецепт · каркас (mesh-ядро)',
    lang: 'python',
  },
  {
    unit: 'kspframe',
    file: 'frame_gen.py',
    group: 'рецепты',
    title: 'рецепт · каркас (генерация)',
    lang: 'python',
  },
];

// минимальный yaml-dump для простых данных (dict/list/scalars) —
// спеки панелей плоские, этого достаточно; парсинг обратно делает питон.
function fmtScalar(x) {
  if (x === null || x === undefined) return 'null';
  if (typeof x === 'boolean') return x ? 'true' : 'false';
  if (typeof x === 'number') return String(x);
  return String(x);
}
const isScalar = v => v === null || typeof v !== 'object';

function yamlDump(obj) { return dumpMapping(obj, 0); }

function dumpInlineOrBlock(v, ind) {
  if (isScalar(v)) return ' ' + fmtScalar(v);
  if (Array.isArray(v) && !v.length) return ' []';
  if (Array.isArray(v) && v.every(isScalar))
    return ' [' + v.map(fmtScalar).join(', ') + ']';
  if (Array.isArray(v)) return '\n' + dumpSeq(v, ind);
  return '\n' + dumpMapping(v, ind + 1);
}

function dumpMapping(m, ind) {
  const pad = '  '.repeat(ind);
  return Object.entries(m).map(([k, v]) =>
    pad + k + ':' + dumpInlineOrBlock(v, ind)).join('\n');
}

function dumpSeq(arr, ind) {
  const pad = '  '.repeat(ind);
  return arr.map(item => {
    if (isScalar(item)) return pad + '- ' + fmtScalar(item);
    const entries = Object.entries(item);
    if (!entries.length) return pad + '- {}';
    const [k0, v0] = entries[0];
    const head = pad + '- ' + k0 + ':' + dumpInlineOrBlock(v0, ind + 1);
    const rest = entries.slice(1).map(([k, v]) =>
      pad + '  ' + k + ':' + dumpInlineOrBlock(v, ind + 1));
    return [head, ...rest].join('\n');
  }).join('\n');
}

// python-модули компилятора — тоже документы редактора: pyLoaded —
// что сейчас исполнено в неймспейсе pyodide; правка модуля (или сброс
// правки) переисполняет его исходник перед компиляцией — билдеры зовут
// функции из общего неймспейса, подмена определений прозрачна
const PYMODULES = ['detail_dsl.py', 'sandwich_mesh.py', 'k1_mesh.py', 'openings_mesh.py', 'wood_materials.py', 'pool_mesh.py', 'partitions_mesh.py', 'frame_mesh.py', 'frame_gen.py'];
const pyLoaded = new Map();
let py = null;
let booting = null;
async function bootPyodide(statusFn) {
  if (py) return py;
  if (booting) return booting;
  booting = (async () => {
    statusFn('загрузка Pyodide с CDN…');
    if (!window.loadPyodide) {
      await new Promise((res, rej) => {
        const s = document.createElement('script');
        s.src = 'https://cdn.jsdelivr.net/pyodide/v0.27.5/full/pyodide.js';
        s.onload = res; s.onerror = () => rej(new Error('CDN pyodide недоступен'));
        document.head.appendChild(s);
      });
    }
    const p = await window.loadPyodide();
    statusFn('пакеты: numpy, shapely, Pillow, trimesh, pyyaml…');
    await p.loadPackage(['numpy', 'scipy', 'shapely', 'Pillow', 'micropip']);
    const micropip = p.pyimport('micropip');
    await micropip.install(['trimesh', 'pyyaml']);
    p.runPython(PYBOOT);
    statusFn('модули компилятора: sandwich_mesh, k1_mesh…');
    for (const mod of PYMODULES) {
      const src = await (await fetch('./data/' + mod, { cache: 'no-store' })).text();
      p.runPython(src);
      pyLoaded.set(mod, src);
    }
    py = p;
    window._livepy = p;
    return p;
  })();
  return booting;
}

export async function initLiveEdit(viewEl, opts) {
  const { scene, camera, controls } = opts;
  // --- DOM ---
  const dock = document.createElement('div');
  dock.id = 'livedock';
  dock.innerHTML = `
    <div id="livehead">
      <span class="lvt">код</span>
      <span id="livestatus">выберите документ</span>
      <span class="lvsep"></span>
      <button id="livediffbtn" title="сравнение правок с оригиналом — что уйдёт в репо">Δ diff</button>
      <button id="livereset" title="вернуть исходный текст файла из модели">сброс</button>
      <button id="livecopy" title="скопировать текст в буфер">копировать</button>
      <button id="liveapply" title="записать правки в файлы репозитория (выбрать папку acvitania)">⇩ применить</button>
      <button id="liveclose" title="закрыть редактор">×</button>
    </div>
    <div id="livebody"><div id="livefiles"></div><div id="liveeditor"></div><div id="livediff"></div></div>
    <div id="livenote">«применить» пишет правки в data/ репозитория · входы каркаса после записи требуют generate_frame.py + export</div>`;
  viewEl.appendChild(dock);
  const edWrap = dock.querySelector('#liveeditor');
  const diffWrap = dock.querySelector('#livediff');
  const ta = await initEditor(edWrap, diffWrap);

  async function initEditor(wrap, diffWrap) {
    const fallback = document.createElement('textarea');
    try {
      await new Promise((res, rej) => {
        const sc = document.createElement('script');
        sc.src = 'https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs/loader.js';
        sc.onload = res;
        sc.onerror = rej;
        document.head.appendChild(sc);
      });
      window.MonacoEnvironment = {
        getWorkerUrl: () => URL.createObjectURL(new Blob([
          'self.MonacoEnvironment={baseUrl:"https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/"};importScripts("https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs/base/worker/workerMain.js")'],
          { type: 'text/javascript' })),
      };
      const monaco = await new Promise(res => {
        window.require.config({ paths: { vs: 'https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs' } });
        window.require(['vs/editor/editor.main'], () => res(window.monaco));
      });
      const ed = monaco.editor.create(wrap, {
        value: '',
        language: 'yaml',
        theme: 'vs',
        fontSize: 12,
        lineNumbers: 'on',
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        automaticLayout: true,
        tabSize: 2,
        renderWhitespace: 'none',
        folding: true,
        wordWrap: 'off',
      });
      const models = new Map();
      // diff-ревью перед apply: оригинал слева, правки справа;
      // modified read-only — это ревью, правка в основном режиме
      const diffEd = monaco.editor.createDiffEditor(diffWrap, {
        readOnly: true,
        originalEditable: false,
        renderSideBySide: true,
        fontSize: 12,
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        automaticLayout: true,
      });
      let diffModels = null;
      return {
        monaco: true,
        // показ diff'а для ключа: пересоздаём модели при смене языка
        setDiff: (orig, mod, lang) => {
          if (diffModels) {
            if (diffModels.lang !== lang) {
              diffModels.original.dispose();
              diffModels.modified.dispose();
              diffModels = null;
            }
          }
          if (!diffModels) {
            diffModels = {
              lang,
              original: monaco.editor.createModel('', lang),
              modified: monaco.editor.createModel('', lang),
            };
            diffEd.setModel({ original: diffModels.original, modified: diffModels.modified });
          }
          diffModels.original.setValue(orig);
          diffModels.modified.setValue(mod);
        },
        hasDiff: true,
        // язык меняем через отдельные модели — иначе yaml/json подсветка залипает
        setContent: (v, lang, key) => {
          if (!models.has(key + ':' + lang))
            models.set(key + ':' + lang, monaco.editor.createModel(v, lang));
          const m = models.get(key + ':' + lang);
          if (m.getValue() !== v && !m._dirty) m.setValue(v);
          ed.setModel(m);
        },
        getValue: () => ed.getValue(),
        onChange: fn => ed.onDidChangeModelContent(() => fn()),
        focus: () => ed.focus(),
      };
    } catch (e) {
      console.warn('monaco недоступен, fallback textarea', e);
      fallback.id = 'liveyaml';
      fallback.spellcheck = false;
      wrap.appendChild(fallback);
      return {
        monaco: false,
        setContent: v => { fallback.value = v; },
        getValue: () => fallback.value,
        onChange: fn => fallback.addEventListener('input', fn),
        focus: () => fallback.focus(),
        setDiff: null,
        hasDiff: false,
      };
    }
  }
  const st = dock.querySelector('#livestatus');

  // --- состояние документов ---
  // originals: file -> исходный текст/данные; edited: file|file+panel -> текст
  const originals = new Map();
  const edited = new Map();
  const panelsBySpec = {};   // panel id -> spec object (sandwich)
  let zcl = 0;
  // clearance — константа здания; race порядка загрузки файлов не имеет
  // права опускать каркас/купели/перегородки на полметра: резолвим
  // eagerly и ждём перед каждой компиляцией, использующей ZCL
  let zclReady = null;
  function ensureZcl() {
    if (zcl) return Promise.resolve(zcl);
    if (!zclReady) zclReady = (async () => {
      const r = await fetch('./data/wall_sandwich.json', { cache: 'no-store' });
      const doc = await r.json();
      zcl = doc.clearance || 0;
      return zcl;
    })();
    return zclReady;
  }
  let cur = null;            // { entry, panel? }
  const lastNodes = new Map();  // unit -> Set node ids из последней сборки

  async function loadDoc(entry) {
    if (originals.has(entry.file)) return originals.get(entry.file);
    const r = await fetch('./data/' + entry.file, { cache: 'no-store' });
    const text = await r.text();
    let val = { text };
    if (entry.fragments === 'panels') {
      const doc = JSON.parse(text);
      zcl = doc.clearance || 0;
      for (const p of doc.panels) panelsBySpec[p.panel] = p;
      val.panels = doc.panels.map(p => p.panel);
    }
    originals.set(entry.file, val);
    return val;
  }

  function keyOf(entry, panel) {
    return panel ? `${entry.file}#${panel}` : entry.file;
  }

  function origTextOf(entry, panel) {
    if (panel) return yamlDump({ ...panelsBySpec[panel] }).replace(/^\n/, '');
    const ov = originals.get(entry.file);
    return ov ? ov.text : '';
  }

  function textOf(entry, panel) {
    const key = keyOf(entry, panel);
    if (edited.has(key)) return edited.get(key);
    return origTextOf(entry, panel);
  }

  async function setDoc(entry, panel) {
    await loadDoc(entry);
    cur = { entry, panel };
    if (entry.fragments === 'panels') {
      if (!panel) panel = cur.panel || swPanel || 'L10';
      cur.panel = panel;
      swPanel = panel;
    }
    ta.setContent(textOf(entry, cur.panel), entry.lang, keyOf(entry, cur.panel));
    renderFileTree();
    compileSoon(0);
  }

  // --- дерево файлов (explorer внутри дока) ---
  // группы REGISTRY — вложенные папки по разделителю ' · '; фрагменты
  // сэндвича — дети wall_sandwich.json. Маркер ● — неapplied-правки.
  const treeOpen = new Set(['сендвич стен', 'проёмы', 'интерьер',
                            'сети ВК/К1', 'рецепты', 'каркас']);
  let treeBound = false;

  function esc(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  }

  function isDirty(file) {
    if (edited.has(file)) return true;
    for (const k of edited.keys())
      if (k.startsWith(file + '#')) return true;
    return false;
  }

  function renderFileTree() {
    const host = dock.querySelector('#livefiles');
    if (!host) return;
    // предки текущего файла всегда раскрыты — навигация видна
    if (cur && cur.entry.group) {
      const parts = cur.entry.group.split(' · ');
      for (let i = 1; i <= parts.length; i++)
        treeOpen.add(parts.slice(0, i).join(' · '));
    }
    // вложенность по группам
    const root = { dirs: new Map(), entries: [] };
    for (const r of REGISTRY) {
      const parts = (r.group || 'прочее').split(' · ');
      let node = root;
      for (const part of parts) {
        if (!node.dirs.has(part)) node.dirs.set(part, { dirs: new Map(), entries: [] });
        node = node.dirs.get(part);
      }
      node.entries.push(r);
    }
    const curKey = cur ? keyOf(cur.entry, cur.panel) : null;
    const rows = [];
    const walk = (node, path, depth) => {
      for (const [name, sub] of node.dirs) {
        const full = path ? path + ' · ' + name : name;
        const openD = treeOpen.has(full);
        rows.push(`<div class="lf-dir" data-dir="${esc(full)}" ` +
          `style="padding-left:${5 + depth * 11}px">${openD ? '▾' : '▸'} ${esc(name)}</div>`);
        if (openD) walk(sub, full, depth + 1);
      }
      for (const r of node.entries) {
        const base = r.file.split('/').pop();
        const cls = ['lf-item'];
        if (keyOf(r) === curKey) cls.push('cur');
        if (isDirty(r.file)) cls.push('dirty');
        rows.push(`<div class="${cls.join(' ')}" data-file="${esc(r.file)}" ` +
          `title="${esc(r.title)}" style="padding-left:${15 + depth * 11}px">${esc(base)}</div>`);
        // фрагменты — дети файла (панели сэндвича)
        if (r.fragments === 'panels' && originals.get(r.file) && originals.get(r.file).panels)
          for (const pn of originals.get(r.file).panels) {
            const fcls = ['lf-item', 'frag'];
            if (keyOf(r, pn) === curKey) fcls.push('cur');
            if (edited.has(r.file + '#' + pn)) fcls.push('dirty');
            rows.push(`<div class="${fcls.join(' ')}" data-file="${esc(r.file)}" ` +
              `data-panel="${esc(pn)}" title="панель ${esc(pn)}" ` +
              `style="padding-left:${25 + depth * 11}px">${esc(pn)}</div>`);
          }
      }
    };
    walk(root, '', 0);
    host.innerHTML = rows.join('');
    if (diffBtn) diffBtn.textContent = edited.size ? `Δ diff (${edited.size})` : 'Δ diff';
    updateDiffView();
    if (!treeBound) {
      treeBound = true;
      host.onclick = e => {
        const dirEl = e.target.closest('.lf-dir');
        if (dirEl) {
          const d = dirEl.dataset.dir;
          if (treeOpen.has(d)) treeOpen.delete(d); else treeOpen.add(d);
          renderFileTree();
          return;
        }
        const it = e.target.closest('.lf-item');
        if (!it) return;
        const entry = REGISTRY.find(r => r.file === it.dataset.file);
        if (!entry) return;
        setDoc(entry, it.dataset.panel || undefined);
        // клик по файлу компонента выделяет его объект в сцене —
        // только если нода ровно одна (иначе выбор был бы случайным)
        if (!it.dataset.panel && entry.nodeRe) {
          let hit = null, cnt = 0;
          for (const id of state.nodes.keys())
            if (entry.nodeRe.test(id)) { cnt++; hit = id; if (cnt > 1) break; }
          if (cnt === 1) select(hit);
        }
      };
    }
  }

  // --- компиляция и подмена мешей ---
  const loader = new GLTFLoader();
  let busy = false, queued = false;
  let swPanel = 'L10';  // последняя панель сэндвича — рецепт не знает панели

  // переисполнение python-модулей, чей текст изменился правкой/сбросом
  function syncPyModules() {
    for (const mod of PYMODULES) {
      const ov = originals.get(mod);
      const desired = edited.get(mod) || (ov && ov.text);
      if (desired && desired !== pyLoaded.get(mod)) {
        try {
          py.runPython(desired);
        } catch (e) {
          throw new Error(mod + ': ' + (e.message || e));
        }
        pyLoaded.set(mod, desired);
      }
    }
  }

  // данные compile-unit'а из памяти правок (текущий файл в редакторе
  // может быть python-рецептом, а не json данных — компилируем то,
  // что в памяти юнита, а не содержимое буфера)
  async function unitDataText(file) {
    const e2 = REGISTRY.find(r => r.file === file);
    await loadDoc(e2);
    return edited.get(file) || originals.get(file).text;
  }

  function errText(e) {
    const msg = (e.message || String(e));
    const lines = msg.split('\n').filter(l => l.trim() && !/^[\s^~]+$/.test(l));
    const errl = lines.filter(l => /error/i.test(l));
    return (errl.length ? errl[errl.length - 1] : lines[lines.length - 1] || msg).trim().slice(0, 160);
  }

  async function compile() {
    if (!cur) return;
    // pyodide ещё грузится (переключение файла во время boot) —
    // не роняем пересборку, а перепланируем
    if (!py) { compileSoon(1500); return; }
    if (busy) { queued = true; return; }
    busy = true;
    try {
      await ensureZcl();
      syncPyModules();
      py.runPython('_parts = "{}"');
      if (cur.entry.unit === 'sandwich') {
        const swE = REGISTRY.find(r => r.fragments === 'panels');
        await loadDoc(swE);
        swPanel = cur.panel || swPanel;
        py.globals.set('YAML_TEXT', textOf(swE, swPanel));
        py.globals.set('ZCL', zcl);
        py.runPython(PYBUILD_SANDWICH);
      } else if (cur.entry.unit === 'kspframe' && cur.entry.compKey) {
        // точечная компиляция изменённого компонента
        py.globals.set('COMP_KEY', cur.entry.compKey);
        py.globals.set('COMP_YAML', edited.get(cur.entry.file) || originals.get(cur.entry.file).text);
        py.globals.set('ZCL', zcl);
        py.runPython(PYBUILD_KSPCOMP);
      } else if (cur.entry.unit === 'kspframe') {
        // все компоненты каркаса: правленый текст из памяти или оригинал
        const manifest = await loadManifest();
        const payload = {};
        const fetches = [];
        for (const sub of ['floor', 'walls', 'roof', 'ceilings'])
          for (const mark of manifest[sub]) {
            const file = `components/${sub}/${mark}.yaml`;
            if (!originals.has(file))
              fetches.push(fetch('./data/' + file, { cache: 'no-store' })
                .then(r => r.text()).then(t => originals.set(file, { text: t })));
          }
        if (fetches.length) await Promise.all(fetches);
        for (const sub of ['floor', 'walls', 'roof', 'ceilings'])
          for (const mark of manifest[sub]) {
            const file = `components/${sub}/${mark}.yaml`;
            payload[`${sub}/${mark}`] = edited.get(file) || originals.get(file).text;
          }
        py.globals.set('COMPS_JSON', JSON.stringify(payload));
        py.globals.set('ZCL', zcl);
        py.runPython(PYBUILD_KSPFRAME);
      } else if (cur.entry.unit === 'partitions') {
        py.globals.set('IW_TEXT', await unitDataText('interior_walls.json'));
        py.globals.set('ZCL', zcl);
        py.runPython(PYBUILD_PARTITIONS);
      } else if (cur.entry.unit === 'pools') {
        py.globals.set('POOLS_TEXT', await unitDataText('pools.json'));
        py.globals.set('ZCL', zcl);
        py.runPython(PYBUILD_POOLS);
      } else if (cur.entry.unit === 'windows' || cur.entry.unit === 'doors') {
        const df = cur.entry.unit === 'windows' ? 'windows_world.json' : 'doors_world.json';
        py.globals.set(cur.entry.unit === 'windows' ? 'WINDOWS_TEXT' : 'DOORS_TEXT',
                       await unitDataText(df));
        py.runPython(cur.entry.unit === 'windows' ? PYBUILD_WINDOWS : PYBUILD_DOORS);
      } else if (cur.entry.unit === 'k1') {
        // три файла сети: правленый текст из памяти или оригинал
        for (const [file, gvar] of [
          ['k1_branches.json', 'K1_BRANCHES'],
          ['k1_wells.json', 'K1_WELLS'],
          ['vk_fixtures.json', 'VK_FIXTURES'],
        ]) {
          const e2 = REGISTRY.find(r => r.file === file);
          await loadDoc(e2);
          py.globals.set(gvar, edited.get(file) || originals.get(file).text);
        }
        py.runPython(PYBUILD_K1);
      }
      const ms = py.runPython('_ms');
      const nf = py.runPython('_nf');
      const nodes = py.runPython('_nodes').toJs();
      let partsPy = {};
      try { partsPy = JSON.parse(py.runPython('_parts') || '{}'); } catch (e) {}
      const buf = py.runPython('glb').toJs({ copy: true });
      const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
      loader.parse(ab, '', gltf => {
        if (cur.entry.unit === 'sandwich')
          swapSandwich(swPanel, gltf.scene, nodes);
        else
          swapNodes(cur.entry.compKey || cur.entry.unit, gltf.scene, nodes, partsPy);
        const label = cur.entry.unit === 'sandwich'
          ? swPanel : cur.entry.title;
        st.textContent = `${label} · OK ${ms} мс · граней ${nf}`;
        st.className = 'ok';
      }, err => { st.textContent = 'GLB: ' + err; st.className = 'err'; });
    } catch (e) {
      st.textContent = 'ошибка: ' + errText(e);
      console.error('liveedit compile', e.message || e);
      st.className = 'err';
    }
    busy = false;
    if (queued) { queued = false; compile(); }
  }

  let deb = null;
  function compileSoon(ms = 450) {
    clearTimeout(deb);
    deb = setTimeout(compile, ms);
  }

  // бейкинг мировых матриц мешей пересборки, сгруппированных по ключу —
  // перепривязка к holder разрывает цепочку родителей gltf-сцены
  function bakeByKey(gscene, keyFn) {
    gscene.updateMatrixWorld(true);
    const byKey = new Map();
    gscene.traverse(o => {
      if (o.isMesh) {
        const key = keyFn(o.name);
        if (!byKey.has(key)) byKey.set(key, []);
        o.matrix.copy(o.matrixWorld);
        o.matrixAutoUpdate = false;
        byKey.get(key).push(o);
      }
    });
    return byKey;
  }

  function clearHolder(h) {
    for (const old of [...h.children]) {
      h.remove(old);
      if (old.geometry) old.geometry.dispose();
    }
  }

  function fillHolder(h, meshes) {
    clearHolder(h);
    for (const m of meshes) h.add(m);
  }

  // подмена сэндвича: меши слоёв в holder-ноды sandwich-<panel>-<layer>
  function swapSandwich(panel, gscene, layers) {
    const byLayer = bakeByKey(gscene, n => n.split(/[~.]/)[0]);
    const prefix = `sandwich-${panel}-`;
    const existing = new Map();
    for (const [id, h] of state.nodes)
      if (id.startsWith(prefix)) existing.set(id.slice(prefix.length), { id, h });
    for (const [layer, meshes] of byLayer) {
      let rec = existing.get(layer);
      if (!rec) {
        const h = new THREE.Group();
        h.name = prefix + layer;
        rec = { id: h.name, h };
        const anySibling = existing.values().next().value;
        (anySibling ? anySibling.h.parent : scene).add(h);
        state.nodes.set(rec.id, h);
        if (!state.parts[rec.id])
          state.parts[rec.id] = { grp: ['Сэндвич стен', panel, layer],
                                  label: rec.id };
      }
      fillHolder(rec.h, meshes);
      existing.delete(layer);
    }
    for (const rec of existing.values()) clearHolder(rec.h);
  }

  // grp-пути новых нод: паспорт из компиляции в приоритете,
  // иначе — по префиксу id (та же конвенция, что в export_building_glb)
  const GRP_PREFIX = [
    ['window-', ['Окна']],
    ['door-', ['Двери']],
    ['pool-', ['Наполнение террас']],
    ['truss-', ['Каркас', 'Пол', 'Фермы']],
    ['wall-', ['Каркас', 'Стены', 'Панели']],
    ['ceiling-', ['Каркас', 'Кровля', 'Потолки парной']],
    ['roof-', ['Каркас', 'Кровля', 'Панели']],
    ['frame_member-', ['Каркас']],
    ['partition-', ['Перегородки']],
    ['k1-', ['Водоснабжение и канализация', 'Канализация']],
    ['vk-', ['Водоснабжение и канализация']],
    ['shower', ['Водоснабжение и канализация', 'Сантехприборы']],
    ['wc', ['Водоснабжение и канализация', 'Сантехприборы']],
  ];
  function grpFallback(node) {
    for (const [pref, grp] of GRP_PREFIX)
      if (node.startsWith(pref)) return grp;
    return ['Прочее'];
  }

  // holder ноды в сцене: существующий или новый (нода появилась правкой —
  // добавили сток/окно/стойку в json). Новые регистрируются в state.nodes
  // и state.parts, иначе их нет ни в дереве, ни в выборке
  function ensureHolder(node, passport) {
    let h = state.nodes.get(node);
    if (h) return { h, created: false };
    h = new THREE.Group();
    h.name = node;
    const anyH = state.nodes.values().next().value;
    (anyH ? anyH.parent : scene).add(h);
    state.nodes.set(node, h);
    const pp = passport || {};
    state.parts[node] = { grp: pp.grp || grpFallback(node),
                          label: pp.label || node, ...pp };
    return { h, created: true };
  }

  // подмена node-юнитов (сеть К1, окна, двери): меши сгруппированы
  // по нодам — заменяем содержимое holder-нод целиком; ноды, исчезнувшие
  // из пересборки, опустошаются (иначе бы висели фантомами)
  function swapNodes(unit, gscene, nodeIds, partsPy = {}) {
    const byNode = bakeByKey(gscene, n => n.split('~')[0]);
    const prev = lastNodes.get(unit) || new Set();
    const now = new Set(nodeIds);
    let created = false;
    for (const [node, meshes] of byNode) {
      const r = ensureHolder(node, partsPy[node]);
      created = created || r.created;
      fillHolder(r.h, meshes);
    }
    for (const old of prev)
      if (!now.has(old) && state.nodes.get(old))
        clearHolder(state.nodes.get(old));
    lastNodes.set(unit, now);
    if (created) notify('visible');  // дерево перерендерится — новые ноды видны
  }

  // --- diff-ревью перед apply: оригинал vs правки текущего файла ---
  let diffMode = false;
  const diffBtn = dock.querySelector('#livediffbtn');

  function updateDiffView() {
    if (!diffMode || !cur || !ta.setDiff) return;
    const key = keyOf(cur.entry, cur.panel);
    const orig = origTextOf(cur.entry, cur.panel);
    ta.setDiff(orig, edited.get(key) || orig, cur.entry.lang);
  }

  function setDiffMode(v) {
    if (v && !ta.setDiff) {
      st.textContent = 'diff недоступен: monaco не загрузился';
      st.className = 'err';
      return;
    }
    diffMode = v;
    edWrap.style.display = diffMode ? 'none' : '';
    diffWrap.style.display = diffMode ? 'block' : 'none';
    diffBtn.classList.toggle('on', diffMode);
    if (diffMode && cur) {
      // ревизия того, что уйдёт в репо: если текущий файл чист —
      // прыгаем на первую правку
      if (!edited.has(keyOf(cur.entry, cur.panel)) && edited.size) {
        const first = [...edited.keys()][0];
        const hash = first.indexOf('#');
        const file = hash < 0 ? first : first.slice(0, hash);
        const entry = REGISTRY.find(r => r.file === file);
        if (entry) {
          setDoc(entry, hash < 0 ? undefined : first.slice(hash + 1));
          return;  // setDoc → renderFileTree → updateDiffView
        }
      }
      updateDiffView();
    }
  }

  diffBtn.onclick = () => setDiffMode(!diffMode);

  // --- события UI ---
  ta.onChange(() => {
    if (!cur) return;
    const key = keyOf(cur.entry, cur.panel);
    const v = ta.getValue();
    // правка, совпадающая с оригиналом, — не правка: иначе программный
    // setValue при сбросе сам пересоздавал бы запись в edited
    if (v === origTextOf(cur.entry, cur.panel)) edited.delete(key);
    else edited.set(key, v);
    renderFileTree();  // маркеры неapplied-правок
    compileSoon();
  });
  dock.querySelector('#liveclose').onclick = () => setOpen(false);
  dock.querySelector('#livereset').onclick = () => {
    if (!cur) return;
    edited.delete(keyOf(cur.entry, cur.panel));
    ta.setContent(textOf(cur.entry, cur.panel), cur.entry.lang, keyOf(cur.entry, cur.panel));
    renderFileTree();
    compileSoon(0);
  };
  dock.querySelector('#livecopy').onclick = async () => {
    await navigator.clipboard.writeText(ta.getValue());
    st.textContent = 'текст в буфере';
    st.className = 'ok';
  };

  // --- применение правок в репозиторий (File System Access API) ---
  // файлы compile-unit'ов лежат в data/ репы acvitania; handle папки
  // спрашиваем один раз за сессию. Целые файлы пишем как есть (json),
  // сэндвич — мержим yaml-фрагменты панелей в json-документ в питоне.
  let repoDir = null;
  dock.querySelector('#liveapply').onclick = async () => {
    if (!edited.size) { st.textContent = 'нет правок'; st.className = 'ok'; return; }
    if (!window.showDirectoryPicker) {
      st.textContent = 'запись недоступна: нужен Chromium';
      st.className = 'err';
      return;
    }
    try {
      if (!repoDir)
        repoDir = await window.showDirectoryPicker({ id: 'acvitania-repo', mode: 'readwrite' });
      // python-рецепты лежат не в data/: pool_mesh — в tools/, остальные
      // модули компилятора — в compiler/
      const PYTOOLS = new Set(['pool_mesh.py', 'bench_mesh.py']);
      const rootFor = async file =>
        repoDir.getDirectoryHandle(
          file.endsWith('.py') ? (PYTOOLS.has(file) ? 'tools' : 'compiler') : 'data');
      const files = new Map();  // file -> [panel|null, ...]
      for (const key of edited.keys()) {
        const hash = key.indexOf('#');
        const file = hash < 0 ? key : key.slice(0, hash);
        if (!files.has(file)) files.set(file, []);
        files.get(file).push(hash < 0 ? null : key.slice(hash + 1));
      }
      const written = [];
      for (const [file, panels] of files) {
        let content;
        if (panels.includes(null)) {
          content = edited.get(file);
          if (file.endsWith('.json')) JSON.parse(content);  // не писать битый json в репо
        } else {
          const frags = {};
          for (const pn of panels) frags[pn] = edited.get(file + '#' + pn);
          py.globals.set('ORIG_JSON', originals.get(file).text);
          py.globals.set('FRAGS_JSON', JSON.stringify(frags));
          py.runPython(`
import json as _json, yaml as _yaml
_doc = _json.loads(ORIG_JSON)
for _pn, _yt in _json.loads(FRAGS_JSON).items():
    _spec = _yaml.safe_load(_yt)
    for _i, _pp in enumerate(_doc['panels']):
        if _pp['panel'] == _pn:
            _doc['panels'][_i] = _spec
            break
_out = _json.dumps(_doc, ensure_ascii=False, indent=1)
`);
          content = py.runPython('_out');
        }
        // вложенные пути (components/floor/HN55.yaml): идём по подпапкам
        let dir = await rootFor(file);
        const parts = file.split('/');
        for (const seg of parts.slice(0, -1))
          dir = await dir.getDirectoryHandle(seg);
        if (file.endsWith('.yaml')) {
          // не писать битый yaml в репо — проверка парсом в питоне
          py.globals.set('YAML_VALIDATE', content);
          py.runPython('import yaml as _yv\n_yv.safe_load(YAML_VALIDATE)');
        }
        if (file.endsWith('.py')) {
          // не писать синтаксически битый python в репо
          py.globals.set('PY_VALIDATE', content);
          py.runPython('compile(PY_VALIDATE, "liveedit", "exec")');
        }
        const fh = await dir.getFileHandle(parts[parts.length - 1], { create: true });
        const w = await fh.createWritable();
        await w.write(content);
        await w.close();
        written.push(file);
        // память правок схлопывается в новый оригинал
        const ov = originals.get(file) || {};
        ov.text = content;
        originals.set(file, ov);
        if (!panels.includes(null)) {
          const doc = JSON.parse(content);
          for (const pp of doc.panels) panelsBySpec[pp.panel] = pp;
        }
        for (const pn of panels) edited.delete(pn ? file + '#' + pn : file);
      }
      const kspHit = written.filter(f => f.startsWith('components/'));
      const pyHit = written.filter(f => f.endsWith('.py'));
      st.textContent = 'записано в репо: ' + written.join(', ') +
        (kspHit.length ? ' · входы каркаса — перегенерируйте: generate_frame.py + export' : '') +
        (pyHit.length ? ' · рецепты вступят в артефакт после export_building_glb' : '');
      st.className = 'ok';
      renderFileTree();
    } catch (e) {
      st.textContent = 'запись: ' + errText(e);
      console.error('liveedit apply', e);
      st.className = 'err';
    }
  };

  // связка со сценой (secondary): клик по ноде подхватывает файл/фрагмент
  on(what => {
    if (what !== 'select' || !open || !state.selected) return;
    for (const entry of REGISTRY) {
      const m = entry.nodeRe && entry.nodeRe.exec(state.selected);
      if (!m) continue;
      if (entry.fragments === 'panels') {
        if (panelsBySpec[m[1]] && (cur?.entry !== entry || cur?.panel !== m[1]))
          setDoc(entry, m[1]);
      } else if (cur?.entry !== entry) {
        setDoc(entry);
      }
      break;
    }
  });

  // --- открытие/закрытие ---
  let open = false;
  async function setOpen(v) {
    open = v;
    dock.classList.toggle('open', v);
    btn.classList.toggle('on', v);
    if (v) {
      st.textContent = 'загрузка…';
      st.className = '';
      try {
        await loadManifest();
        // панели сэндвича — дети файла в дереве: грузим заранее
        const swE0 = REGISTRY.find(r => r.fragments === 'panels');
        if (swE0) await loadDoc(swE0);
        renderFileTree();
        await bootPyodide(msg => { st.textContent = msg; st.className = ''; });
        // стартовый документ: по выбранной ноде или сэндвич L10
        let entry = REGISTRY[0], panel = 'L10';
        if (state.selected) {
          for (const r of REGISTRY) {
            const m = r.nodeRe && r.nodeRe.exec(state.selected);
            if (m) {
              entry = r;
              if (r.fragments === 'panels' && panelsBySpec[m[1]]) panel = m[1];
              break;
            }
          }
        }
        await loadDoc(entry);
        setDoc(entry, entry.fragments === 'panels' ? panel : undefined);
      } catch (e) {
        st.textContent = 'boot: ' + (e.message || e);
        st.className = 'err';
      }
    }
  }

  // кнопка в vbar
  const btn = document.createElement('button');
  btn.id = 'vcode';
  btn.title = 'live-редактор исходников — YAML/JSON рецепты модели, пересборка в браузере (Pyodide)';
  btn.innerHTML = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M6 4 L2.5 8 L6 12"/><path d="M10 4 L13.5 8 L10 12"/></svg>';
  btn.onclick = () => setOpen(!open);
  const vbar = viewEl.querySelector('#vbar');
  vbar.insertBefore(btn, vbar.querySelector('.vsep'));

  return { setOpen };
}
