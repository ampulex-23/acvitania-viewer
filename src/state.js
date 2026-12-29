// Единый источник истины: viewMode, selected, hovered, isolation.
// Все три панели (дерево / 3D / инспектор) реагируют через подписку.

export const state = {
  viewMode: 'full',      // full | section | section_neg
  selected: null,        // part id
  hovered: null,
  isolated: false,       // изоляция активна (виден поднабор)
  parts: {},             // parts.json
  nodes: new Map(),      // part id -> Object3D
};

const subs = new Set();
export function on(fn) { subs.add(fn); }
function emit(what) { for (const fn of subs) fn(what); }
// внешний пинок подписчиков (liveedit: появились/исчезли ноды — дерево перерендерит)
export function notify(what) { emit(what); }

export function select(id) {
  if (state.selected === id) return;
  state.selected = id;
  emit('select');
  updateHash();
}

export function deselect() {
  if (!state.selected) return;
  state.selected = null;
  emit('select');
  updateHash();
}

export function setView(mode) {
  state.viewMode = mode;
  emit('view');
  updateHash();
}

export function toggleVisible(id, force) {
  const n = state.nodes.get(id);
  if (!n) return;
  n.visible = force !== undefined ? force : !n.visible;
  emit('visible');
}

export function setAllVisible(v) {
  for (const n of state.nodes.values()) n.visible = v;
  state.isolated = false;
  emit('visible');
}

// Изоляция: виден только поднабор ids. Повторный вызов без аргументов
// или clearIsolation — снять. Изоляция — это тоже visibility, поэтому
// дерево честно показывает глазами, что видимо.
export function isolate(ids) {
  const keep = new Set(Array.isArray(ids) ? ids : [ids]);
  for (const [k, n] of state.nodes) n.visible = keep.has(k);
  state.isolated = true;
  emit('visible');
}

export function clearIsolation() {
  for (const n of state.nodes.values()) n.visible = true;
  state.isolated = false;
  emit('visible');
}

// Переключалка для кнопки/шортката: изоляция активна → снять,
// иначе изолировать выбранный узел (если есть выбор).
export function toggleIsolateSelected() {
  if (state.isolated) { clearIsolation(); return true; }
  if (state.selected) { isolate([state.selected]); return true; }
  return false;
}

// Сколько сейчас видно — для статуса в футере/тулбаре
export function visibleCount() {
  let v = 0;
  for (const n of state.nodes.values()) if (n.visible) v++;
  return [v, state.nodes.size];
}

// URL hash: #part=grate&view=section_neg&cam=x,y,z&tgt=x,y,z
export let savedCam = null;   // [x,y,z] | null — из hash при старте
export let savedTgt = null;

export function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  const arr = s => s ? s.split(',').map(Number) : null;
  savedCam = arr(h.get('cam'));
  savedTgt = arr(h.get('tgt'));
  return { part: h.get('part'), view: h.get('view') };
}

export function setCamHash(pos, tgt) {
  const f = v => Math.round(v);
  savedCam = [f(pos.x), f(pos.y), f(pos.z)];
  savedTgt = [f(tgt.x), f(tgt.y), f(tgt.z)];
  updateHash();
}

function updateHash() {
  const p = new URLSearchParams();
  if (state.selected) p.set('part', state.selected);
  if (state.viewMode !== 'full') p.set('view', state.viewMode);
  if (savedCam) p.set('cam', savedCam.join(','));
  if (savedTgt) p.set('tgt', savedTgt.join(','));
  history.replaceState(null, '', '#' + p.toString());
}
