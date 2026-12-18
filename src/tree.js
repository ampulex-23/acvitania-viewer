import { state, select, toggleVisible, isolate, on } from './state.js';
import { focusObject, focusObjects } from './scene.js';

const treeEl = document.getElementById('tree');
const fltEl = document.getElementById('flt');
const cntEl = document.getElementById('cnt');

// порядок корневых групп
const ROOT_ORDER = ['Сваи', 'Ростверк (сварная рама)', 'Лаги пола (террасы)', 'Каркас'];

// состояние раскрытия переживает ререндеры (видимость/выбор/виды)
const openGroups = new Set();
let firstRender = true;

export function initTree() {
  fltEl.addEventListener('input', () => renderTree());
  fltEl.addEventListener('keydown', ev => { if (ev.key === 'Escape') { fltEl.value = ''; renderTree(); } });
  on(what => { if (what === 'select' || what === 'visible' || what === 'view') renderTree(what === 'select'); });
}

export function expandAll() {
  collectGroupKeys().forEach(k => openGroups.add(k));
  renderTree();
}
export function collapseAll() {
  openGroups.clear();
  renderTree();
}

function collectGroupKeys() {
  const keys = [];
  const walk = (node, path) => {
    if (node.children.size) keys.push(path.join('/'));
    for (const [k, ch] of node.children) walk(ch, [...path, k]);
  };
  const root = buildTree();
  for (const [k, ch] of root.children) walk(ch, [k]);
  return keys;
}

// вложенное дерево из grp-путей parts.json:
// node = { children: Map<name, node>, ids: [] }
function buildTree() {
  const root = { children: new Map(), ids: [] };
  for (const id of state.nodes.keys()) {
    const grp = state.parts[id]?.grp;
    const path = Array.isArray(grp) && grp.length ? grp : ['Прочее'];
    let cur = root;
    for (const seg of path) {
      if (!cur.children.has(seg)) cur.children.set(seg, { children: new Map(), ids: [] });
      cur = cur.children.get(seg);
    }
    cur.ids.push(id);
  }
  return root;
}

function collectIds(node) {
  let out = [...node.ids];
  for (const ch of node.children.values()) out = out.concat(collectIds(ch));
  return out;
}

// --- виджеты строк -----------------------------------------------------------

function eyeBtn(visState) {
  // visState: 'on' | 'off' | 'partial'
  const eye = document.createElement('span');
  eye.className = 'eye ' + visState;
  eye.textContent = visState === 'off' ? '–' : '👁';
  eye.title = visState === 'off' ? 'показать' : 'скрыть';
  return eye;
}

function visOf(ids) {
  let v = 0;
  for (const id of ids) if (state.nodes.get(id)?.visible) v++;
  return v === 0 ? 'off' : (v === ids.length ? 'on' : 'partial');
}

function leafRow(id, label, depth) {
  const n = state.nodes.get(id);
  const r = document.createElement('div');
  r.className = 'row' + (id === state.selected ? ' sel' : '') + (n.visible ? '' : ' off');
  r.dataset.id = id;
  r.title = id;
  r.style.paddingLeft = (8 + depth * 14) + 'px';

  const eye = eyeBtn(n.visible ? 'on' : 'off');
  eye.onclick = ev => { ev.stopPropagation(); toggleVisible(id); };

  const nm = document.createElement('span');
  nm.className = 'nm';
  nm.textContent = label;
  nm.onclick = () => select(id);
  nm.ondblclick = () => { select(id); focusObject(n); };

  // hover-действия как в КАД-навигаторах: фокус и изоляция в один клик
  const act = document.createElement('span');
  act.className = 'hact';
  const bf = document.createElement('span');
  bf.textContent = '⤢'; bf.title = 'зум к элементу (F)';
  bf.onclick = ev => { ev.stopPropagation(); select(id); focusObject(n); };
  const bi = document.createElement('span');
  bi.textContent = '◎'; bi.title = 'изолировать элемент (I)';
  bi.onclick = ev => { ev.stopPropagation(); select(id); isolate([id]); };
  act.append(bf, bi);

  r.append(eye, nm, act);
  return r;
}

// --- рендер ------------------------------------------------------------------

export function renderTree(expandSel = false) {
  const q = fltEl.value.trim().toLowerCase();
  const root = buildTree();
  treeEl.innerHTML = '';
  let shown = 0, total = 0;

  const renderNode = (node, name, path, depth, container) => {
    const allIds = collectIds(node);
    const ids = allIds.filter(id => !q || id.toLowerCase().includes(q)
      || (state.parts[id]?.label || '').toLowerCase().includes(q)
      || name.toLowerCase().includes(q));
    if (!ids.length) return;
    const key = path.join('/');

    // группа-одиночка без подгрупп — плоская строка с именем группы
    if (!node.children.size && node.ids.length === 1) {
      total++;
      if (state.nodes.get(node.ids[0]).visible) shown++;
      container.appendChild(leafRow(node.ids[0], name, depth));
      return;
    }

    const open = q ? true : openGroups.has(key);   // фильтр всегда раскрывает
    const g = document.createElement('div');
    g.className = 'grp' + (open ? '' : ' closed');
    g.dataset.grp = key;

    const gh = document.createElement('div');
    gh.className = 'gh';
    gh.style.paddingLeft = (4 + depth * 14) + 'px';

    // треугольник — отдельная кликабельная цель (раньше стрелка была
    // частью ::before заголовка и клики по ней уходили в никуда)
    const tw = document.createElement('span');
    tw.className = 'twist';
    tw.title = open ? 'свернуть' : 'развернуть';
    const doToggle = () => {
      if (q) return;   // в фильтре раскрытие не управляется вручную
      const nowOpen = !g.classList.contains('closed');
      g.classList.toggle('closed', nowOpen);
      if (nowOpen) openGroups.delete(key); else openGroups.add(key);
    };
    tw.onclick = ev => { ev.stopPropagation(); doToggle(); };

    const vs = visOf(allIds);
    const geye = eyeBtn(vs);
    geye.onclick = ev => {
      ev.stopPropagation();
      const target = vs !== 'on';    // не всё видно → довключать; всё видно → скрыть
      for (const id of allIds) toggleVisible(id, target);
    };

    const gname = document.createElement('span');
    gname.className = 'gnm';
    gname.textContent = `${name} (${ids.length})`;
    gname.onclick = doToggle;

    // hover-действия группы: зум ко всему содержимому и изоляция —
    // как у листовых строк; изоляция группы — типовой сценарий
    // «покажи только каркас/только пирог»
    const gact = document.createElement('span');
    gact.className = 'hact';
    const gbf = document.createElement('span');
    gbf.textContent = '⤢'; gbf.title = 'зум к группе';
    gbf.onclick = ev => {
      ev.stopPropagation();
      focusObjects(allIds.map(id => state.nodes.get(id)).filter(Boolean));
    };
    const gbi = document.createElement('span');
    gbi.textContent = '◎'; gbi.title = 'изолировать группу';
    gbi.onclick = ev => { ev.stopPropagation(); isolate(allIds); };
    gact.append(gbf, gbi);

    gh.append(tw, geye, gname, gact);
    g.appendChild(gh);

    const rows = document.createElement('div');
    rows.className = 'rows';

    // подгруппы вначале, затем листовые детали; числовые имена по номеру
    const kids = [...node.children.keys()].sort((a, b) => {
      const na = parseFloat(a.replace(/[^\d.]/g, '')), nb = parseFloat(b.replace(/[^\d.]/g, ''));
      if (!isNaN(na) && !isNaN(nb)) return na - nb;
      return a.localeCompare(b, 'ru');
    });
    for (const k of kids) renderNode(node.children.get(k), k, [...path, k], depth + 1, rows);

    // короткие подписи: общий префикс соседей по группе до последнего «—»
    // срезается — контекст и так даёт группа («СПА … корпус 1 — свая 12»
    // в группе «Сваи» читается просто «свая 12»)
    const ids2 = [];
    for (const id of node.ids.sort()) {
      const label = state.parts[id]?.label || id;
      if (q && !id.toLowerCase().includes(q) && !label.toLowerCase().includes(q)
          && !name.toLowerCase().includes(q)) continue;
      ids2.push([id, label]);
    }
    let cut = 0;
    if (ids2.length > 1 && !q) {
      let p = ids2[0][1];
      for (const [, l] of ids2.slice(1)) {
        while (p && !l.startsWith(p)) p = p.slice(0, -1);
      }
      const dash = p.lastIndexOf('—');
      if (dash >= 3) cut = dash + 1;
    }
    for (const [id, label] of ids2) {
      total++;
      if (state.nodes.get(id).visible) shown++;
      let short = cut ? label.slice(cut).trim() : label;
      if (!short) short = label;
      rows.appendChild(leafRow(id, short, depth + 1));
    }
    g.appendChild(rows);
    container.appendChild(g);
  };

  const roots = [...root.children.keys()].sort((a, b) => {
    const ia = ROOT_ORDER.indexOf(a), ib = ROOT_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b, 'ru');
  });
  for (const k of roots) renderNode(root.children.get(k), k, [k], 0, treeEl);
  if (root.ids.length) {
    const misc = { children: new Map(), ids: root.ids };
    renderNode(misc, 'Прочее', ['Прочее'], 0, treeEl);
  }

  // первый рендер: корни раскрыты — как обозреватель проекта в КАД
  if (firstRender && !q) {
    firstRender = false;
    for (const k of roots) openGroups.add(k);
    renderTree(expandSel);
    return;
  }

  if (cntEl) cntEl.textContent = `${shown}/${total}`;
  scrollSelIntoView(expandSel);
}

function scrollSelIntoView(expand) {
  const el = treeEl.querySelector('.row.sel');
  if (el) {
    if (expand) {
      let grp = el.closest('.grp');
      while (grp) {
        grp.classList.remove('closed');
        if (grp.dataset.grp) openGroups.add(grp.dataset.grp);
        grp = grp.parentElement?.closest('.grp');
      }
    }
    el.scrollIntoView({ block: 'nearest' });
  }
}
