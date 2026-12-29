// Live-редактор сэндвич-панелей: YAML-спека → компиляция реальным
// compiler/sandwich_mesh.py в Pyodide (CPython/wasm) → горячая подмена
// мешей панели в основной сцене. Правки эфемерны — репозиторий не
// изменяется; это предпросмотр «что если». Первая активация тянет
// Pyodide+trimesh с CDN (~10 c), дальше пересборка ~300 мс.
//
// Триангуляция полигонов с отверстиями — FFI-мост к JS earcut
// (vendor/earcut.mjs): C-движков trimesh в Pyodide нет.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import earcut from '../vendor/earcut.mjs';
import { state, on } from './state.js';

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
`;

const PYBUILD = `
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
_layers = sorted(meshes.keys())
`;

// минимальный yaml-dump для простых данных (dict/list/scalars) —
// спеки панелей плоские, этого достаточно; парсинг обратно делает питон.
// ключи внутри элементов списка выравниваются по первому ключу (col dash+2)
function fmtScalar(x) {
  if (x === null || x === undefined) return 'null';
  if (typeof x === 'boolean') return x ? 'true' : 'false';
  if (typeof x === 'number') return String(x);
  return String(x);
}
const isScalar = v => v === null || typeof v !== 'object';

function yamlDump(obj) { return dumpMapping(obj, 0); }

function dumpInlineOrBlock(v, ind) {
  // значение ключа: скаляр/компактный список — инлайн; иначе блок с новой строки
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
    // первый ключ на строке тире, остальные — с отступом dash+2
    const [k0, v0] = entries[0];
    const head = pad + '- ' + k0 + ':' + dumpInlineOrBlock(v0, ind + 1);
    const rest = entries.slice(1).map(([k, v]) =>
      pad + '  ' + k + ':' + dumpInlineOrBlock(v, ind + 1));
    return [head, ...rest].join('\n');
  }).join('\n');
}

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
    await p.loadPackage(['numpy', 'shapely', 'Pillow', 'micropip']);
    const micropip = p.pyimport('micropip');
    await micropip.install(['trimesh', 'pyyaml']);
    p.runPython(PYBOOT);
    statusFn('загрузка compiler/sandwich_mesh.py…');
    const src = await (await fetch('./data/sandwich_mesh.py', { cache: 'no-store' })).text();
    p.runPython(src);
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
      <select id="livepanel" title="панель сэндвича"></select>
      <span id="livestatus">выберите панель</span>
      <span class="lvsep"></span>
      <button id="livereset" title="вернуть исходную спеку панели из модели">сброс</button>
      <button id="livecopy" title="скопировать YAML в буфер">копировать</button>
      <button id="liveclose" title="закрыть редактор">×</button>
    </div>
    <div id="liveeditor"></div>
    <div id="livenote">предпросмотр: правки не пишутся в репозиторий · пересборка при вводе · ошибки — в статусе выше</div>`;
  viewEl.appendChild(dock);
  // Monaco Editor (VS Code) с CDN; fallback — простая textarea.
  // единый интерфейс: getValue/setValue/onChange
  const edWrap = dock.querySelector('#liveeditor');
  const ta = await initEditor(edWrap);

  async function initEditor(wrap) {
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
          'importScripts("https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs/base/worker/workerMain.js")'],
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
      const listeners = [];
      return {
        monaco: true,
        getValue: () => ed.getValue(),
        setValue: v => ed.setValue(v),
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
        getValue: () => fallback.value,
        setValue: v => { fallback.value = v; },
        onChange: fn => fallback.addEventListener('input', fn),
        focus: () => fallback.focus(),
      };
    }
  }
  const st = dock.querySelector('#livestatus');
  const sel = dock.querySelector('#livepanel');

  let specs = null;
  let zcl = 0;        // исходные спеки из wall_sandwich.json
  let edited = new Map();  // panel -> YAML текст правок (per-panel память)
  let curPanel = null;

  async function loadSpecs() {
    if (specs) return specs;
    const r = await fetch('./data/wall_sandwich.json', { cache: 'no-store' });
    const doc = await r.json();
    zcl = doc.clearance || 0;
    specs = {};
    for (const p of doc.panels) specs[p.panel] = p;
    // заполняем выпадайку
    sel.innerHTML = Object.keys(specs)
      .map(k => `<option value="${k}">${k}</option>`).join('');
    return specs;
  }

  function yamlOf(panel) {
    if (edited.has(panel)) return edited.get(panel);
    const spec = { ...specs[panel] };
    return yamlDump(spec).replace(/^\n/, '') ;
  }

  function setPanel(panel) {
    if (!specs || !specs[panel]) return;
    curPanel = panel;
    sel.value = panel;
    ta.setValue(yamlOf(panel));
    compileSoon(0);
  }

  // --- компиляция и подмена мешей ---
  const loader = new GLTFLoader();
  let busy = false, queued = false;

  async function compile() {
    if (!py || !curPanel) return;
    if (busy) { queued = true; return; }
    busy = true;
    try {
      py.globals.set('YAML_TEXT', ta.getValue());
      py.globals.set('ZCL', zcl);
      py.runPython(PYBUILD);
      const ms = py.runPython('_ms');
      const nf = py.runPython('_nf');
      const layers = py.runPython('_layers').toJs();
      const buf = py.runPython('glb').toJs({ copy: true });
      const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
      loader.parse(ab, '', gltf => {
        swapPanelMeshes(curPanel, gltf.scene, layers);
        st.textContent = `${curPanel} · OK ${ms} мс · граней ${nf}`;
        st.className = 'ok';
      }, err => { st.textContent = 'GLB: ' + err; st.className = 'err'; });
    } catch (e) {
      const msg = (e.message || String(e));
      // python-трейс: предпочитаем строки вида «XxxError: …», иначе
      // последнюю содержательную (не каретку ^^^)
      const lines = msg.split('\n').filter(l => l.trim() && !/^[\s^~]+$/.test(l));
      const errl = lines.filter(l => /error/i.test(l));
      st.textContent = 'ошибка: ' + (errl.length ? errl[errl.length - 1] : lines[lines.length - 1] || msg).trim().slice(0, 160);
      console.error('liveedit compile', msg);
      st.className = 'err';
    }
    busy = false;
    if (queued) { queued = false; compile(); }
  }

  let deb = null;
  function compileSoon(ms = 400) {
    clearTimeout(deb);
    deb = setTimeout(compile, ms);
  }

  // подмена: меши слоёв из пересборки заменяют детей holder-нод
  // sandwich-<panel>-<layer>; новые слои создают ноды, исчезнувшие —
  // опустошают свои
  function swapPanelMeshes(panel, gscene, layers) {
    gscene.updateMatrixWorld(true);
    const byLayer = new Map();
    gscene.traverse(o => {
      if (o.isMesh) {
        const key = o.name.split(/[~.]/)[0];
        if (!byLayer.has(key)) byLayer.set(key, []);
        // бейкинг мировой матрицы: перепривязка к holder разрывает
        // цепочку родителей — локальная матрица меша недостаточна
        o.matrix.copy(o.matrixWorld);
        o.matrixAutoUpdate = false;
        byLayer.get(key).push(o);
      }
    });
    const prefix = `sandwich-${panel}-`;
    // существующие ноды панели
    const existing = new Map();
    for (const [id, h] of state.nodes) {
      if (id.startsWith(prefix)) existing.set(id.slice(prefix.length), { id, h });
    }
    for (const [layer, meshes] of byLayer) {
      let rec = existing.get(layer);
      if (!rec) {
        // новый слой (например stone добавили в спеку) — новая нода
        const h = new THREE.Group();
        h.name = prefix + layer;
        rec = { id: h.name, h };
        // рядом с siblings — в корень модели, как остальные
        const anySibling = existing.values().next().value;
        (anySibling ? anySibling.h.parent : scene).add(h);
        state.nodes.set(rec.id, h);
      }
      // выносим меши из gltf-сцены (перепривязка мутирует children —
      // поэтому массивом) и честно удаляем старые
      for (const old of [...rec.h.children]) {
        rec.h.remove(old);
        if (old.geometry) old.geometry.dispose();
      }
      for (const m of meshes) rec.h.add(m);
      existing.delete(layer);
    }
    // слои, которых не стало в пересборке — опустошаем ноды
    for (const rec of existing.values()) {
      for (const old of [...rec.h.children]) {
        rec.h.remove(old);
        if (old.geometry) old.geometry.dispose();
      }
    }
  }

  // --- события UI ---
  ta.onChange(() => {
    if (curPanel) edited.set(curPanel, ta.getValue());
    compileSoon();
  });
  sel.onchange = () => setPanel(sel.value);
  dock.querySelector('#liveclose').onclick = () => setOpen(false);
  dock.querySelector('#livereset').onclick = () => {
    if (!curPanel) return;
    edited.delete(curPanel);
    ta.setValue(yamlOf(curPanel));
    compileSoon(0);
  };
  dock.querySelector('#livecopy').onclick = async () => {
    await navigator.clipboard.writeText(ta.getValue());
    st.textContent = 'YAML в буфере';
    st.className = 'ok';
  };

  // связка с выбором в дереве/сцене: клик по слою панели подхватывает её
  on(what => {
    if (what !== 'select' || !open || !state.selected) return;
    const m = /^sandwich-([A-Z0-9]+)-/.exec(state.selected);
    if (m && specs && specs[m[1]] && m[1] !== curPanel) setPanel(m[1]);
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
        await loadSpecs();
        await bootPyodide(msg => { st.textContent = msg; st.className = ''; });
        // первая панель: из выбранной ноды или L10
        const m = state.selected && /^sandwich-([A-Z0-9]+)-/.exec(state.selected);
        setPanel(m && specs[m[1]] ? m[1] : 'L10');
      } catch (e) {
        st.textContent = 'boot: ' + (e.message || e);
        st.className = 'err';
      }
    }
  }

  // кнопка в vbar
  const btn = document.createElement('button');
  btn.id = 'vcode';
  btn.title = 'live-редактор сэндвича — YAML спеки панели, пересборка в браузере (Pyodide)';
  btn.innerHTML = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M6 4 L2.5 8 L6 12"/><path d="M10 4 L13.5 8 L10 12"/></svg>';
  btn.onclick = () => setOpen(!open);
  const vbar = viewEl.querySelector('#vbar');
  vbar.insertBefore(btn, vbar.querySelector('.vsep'));

  return { setOpen };
}
