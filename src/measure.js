// Рулетка: два клика по поверхностям → расстояние между точками.
// UX как в КАД: режим включается кнопкой тулбара (подсвечена) или шорткатом M,
// курсор — перекрестие; первый клик ставит точку A, второй — точку B и
// размерную линию с числом; третий клик начинает новое измерение.
// Esc или повторная кнопка — выход из режима, сброс — крестик в тулбаре.
// Маркеры — постоянного экранного размера (не растут с зумом).
// Точки можно таскать мышью: захват за маркер, перетаскивание по поверхностям.
// Снэп на вершины (кнопка-магнит, по умолчанию вкл): клик/драг прилипает
// к ближайшей вершине в радиусе 14 экранных px — замер «от угла до угла».
import * as THREE from 'three';
import { scene, camera, renderer, controls } from './scene.js';
import { state } from './state.js';

const COL = 0xff7a18;          // оранжевый размерный — не пересекается с outline
const SNAP_PX = 14;            // радиус снэпа/захвата в экранных пикселях
const st = { active: false, pts: [], snap: true, dragIdx: -1 };
let grp = null;                // группа маркеров/линии в сцене
let labelEl, readEl, btnM, btnR, btnS;

function fmtMM(v) {
  return Math.round(Math.abs(v) * 1000).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
}

function makeMarker() {
  const g = new THREE.Group();
  const s = new THREE.Mesh(
    new THREE.SphereGeometry(0.04, 20, 14),
    new THREE.MeshBasicMaterial({ color: COL, depthTest: false }));
  s.renderOrder = 999;
  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(0.068, 0.008, 8, 24),
    new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 0.9 }));
  ring.renderOrder = 999;
  g.add(s, ring);
  return g;
}

function rebuild() {
  if (grp) { scene.remove(grp); grp = null; }
  if (!st.pts.length) { sync(); return; }
  grp = new THREE.Group();
  for (const p of st.pts) {
    const m = makeMarker();
    m.position.copy(p);
    grp.add(m);
  }
  if (st.pts.length === 2) {
    const [a, b] = st.pts;
    const dir = new THREE.Vector3().subVectors(b, a);
    const len = dir.length();
    if (len > 1e-6) {
      const cyl = new THREE.Mesh(
        new THREE.CylinderGeometry(0.012, 0.012, len, 8),
        new THREE.MeshBasicMaterial({ color: COL, depthTest: false, transparent: true, opacity: 0.95 }));
      cyl.renderOrder = 998;
      cyl.position.copy(a).addScaledVector(dir, 0.5);
      cyl.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
      grp.add(cyl);
    }
  }
  scene.add(grp);
  sync();
}

function sync() {
  const two = st.pts.length === 2;
  if (labelEl) labelEl.style.display = two ? 'block' : 'none';
  if (readEl) {
    if (two) {
      const [a, b] = st.pts;
      const d = new THREE.Vector3().subVectors(b, a);
      readEl.innerHTML =
        `<b>${fmtMM(d.length())}</b>&nbsp;мм` +
        `<span class="meas-delta">Δx ${fmtMM(d.x)} · Δy ${fmtMM(d.y)} · Δz ${fmtMM(d.z)}</span>`;
    } else {
      readEl.innerHTML = st.pts.length === 1
        ? '<span class="meas-hint">вторая точка…</span>'
        : '';
    }
  }
  if (btnR) btnR.style.display = st.pts.length ? '' : 'none';
}

// мировой размер одного экранного пикселя в точке — для постоянного
// экранного размера маркеров и склейки снэпа в пикселях
const _wpp = { v: 0.005 };
function worldPerPixelAt(pt) {
  const h = renderer.domElement.getBoundingClientRect().height || 800;
  if (camera.isOrthographicCamera) {
    return ((camera.top - camera.bottom) / camera.zoom) / h;
  }
  const dist = camera.position.distanceTo(pt);
  const fovH = 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  return fovH / h;
}

// маркеры постоянного экранного размера: радиус шара ~6 px, кольца ~10 px
function rescaleMarkers() {
  if (!grp) return;
  for (const m of grp.children) {
    if (m.type !== 'Group') continue;
    const wpp = worldPerPixelAt(m.position);
    const s = (6 * wpp) / 0.04;   // базовый радиус сферы 0.04 м → 6 px
    m.scale.setScalar(Math.max(s, 1e-4));
  }
}

// --- снэп на вершины ---------------------------------------------------------
const _v = new THREE.Vector3();
const _w = new THREE.Vector3();

// ближайшая вершина геометрии объекта к экранной точке (px в rect канваса),
// в радиусе SNAP_PX. возвращает Vector3 мира или null
function nearestVertex(obj, sx, sy, rect) {
  const geom = obj.geometry;
  const pos = geom?.attributes?.position;
  if (!pos) return null;
  let best = null, bestD = SNAP_PX;
  for (let i = 0; i < pos.count; i++) {
    _w.fromBufferAttribute(pos, i);
    obj.localToWorld(_w);
    _v.copy(_w).project(camera);
    if (_v.z > 1 || _v.z < -1) continue;
    const vx = (_v.x + 1) / 2 * rect.width, vy = (-_v.y + 1) / 2 * rect.height;
    const d = Math.hypot(vx - sx, vy - sy);
    if (d < bestD) { bestD = d; best = _w.clone(); }
  }
  return best;
}

// снэп точки клика/драга к вершине, если включён режим
function applySnap(hit, ev, dom) {
  if (!st.snap || !hit?.object) return hit.point.clone();
  const rect = dom.getBoundingClientRect();
  const snapped = nearestVertex(hit.object, ev.clientX - rect.left, ev.clientY - rect.top, rect);
  return snapped || hit.point.clone();
}

// проекция 3D-midpoint в экран — позиция floating label'а, вращение колец
// и постоянный экранный размер маркеров
export function frame() {
  if (!grp) return;
  rescaleMarkers();
  for (const m of grp.children) {
    if (m.type === 'Group') {
      const ring = m.children[1];
      if (ring) ring.quaternion.copy(camera.quaternion);
    }
  }
  if (st.pts.length !== 2 || !labelEl) return;
  // точка за камерой — прячем; тест по знаку вдоль взгляда, а не по
  // NDC z: при far/near 800/0.02 NDC асимптотится чуть выше 1 для
  // валидных видимых точек и резал честные размеры
  const mid = _v.copy(st.pts[0]).add(st.pts[1]).multiplyScalar(0.5);
  const fwd = new THREE.Vector3();
  camera.getWorldDirection(fwd);
  const toPt = new THREE.Vector3().subVectors(mid, camera.position);
  if (toPt.dot(fwd) < 0) { labelEl.style.display = 'none'; return; }
  mid.project(camera);
  labelEl.style.display = 'block';
  // label внутри #view — координаты относительно канваса, без page-смещения
  const r = renderer.domElement.getBoundingClientRect();
  labelEl.style.left = ((mid.x + 1) / 2 * r.width) + 'px';
  labelEl.style.top = ((-mid.y + 1) / 2 * r.height) + 'px';
  const [a, b] = st.pts;
  labelEl.textContent = fmtMM(new THREE.Vector3().subVectors(b, a).length()) + ' мм';
}

// клик рейкаста в режиме рулетки; возвращает true если режим активен
export function measureClick(hit, ev, dom) {
  if (!st.active) return false;
  if (st.dragIdx >= 0) return true;      // это было окончание драга, не клик
  if (st.pts.length === 2) st.pts = [];  // третий клик — новое измерение
  st.pts.push(applySnap(hit, ev, dom));
  rebuild();
  return true;
}

// --- таскание точек ----------------------------------------------------------

// захват: pointerdown в режиме рулетки — попали ли в маркер (экранные px)?
// возвращает индекс точки или -1
export function measureGrabTest(ev, dom) {
  if (!st.active || !st.pts.length) return -1;
  const rect = dom.getBoundingClientRect();
  const sx = ev.clientX - rect.left, sy = ev.clientY - rect.top;
  for (let i = 0; i < st.pts.length; i++) {
    _v.copy(st.pts[i]).project(camera);
    const vx = (_v.x + 1) / 2 * rect.width, vy = (-_v.y + 1) / 2 * rect.height;
    if (Math.hypot(vx - sx, vy - sy) < SNAP_PX + 4) return i;
  }
  return -1;
}

export function measureStartDrag(idx) {
  st.dragIdx = idx;
  if (controls) controls.enabled = false;   // иначе драг крутит камеру
  renderer.domElement.style.cursor = 'move';
}

// драг: hit — свежий рейкаст под курсором (или null если мимо геометрии)
export function measureDrag(hit, ev, dom) {
  if (st.dragIdx < 0) return;
  if (hit) {
    st.pts[st.dragIdx].copy(applySnap(hit, ev, dom));
    rebuild();
  }
}

export function measureEndDrag() {
  if (st.dragIdx < 0) return false;
  st.dragIdx = -1;
  if (controls) controls.enabled = true;
  if (st.active) renderer.domElement.style.cursor = 'crosshair';
  return true;
}

export function measureDragging() { return st.dragIdx >= 0; }

export function measureActive() { return st.active; }

export function measureSnapOn() { return st.snap; }

export function toggleSnap() {
  st.snap = !st.snap;
  if (btnS) btnS.classList.toggle('on', st.snap);
  return st.snap;
}

export function resetMeasure() {
  st.pts = [];
  rebuild();
}

export function setMeasureActive(v) {
  if (v) setMarkerActiveFalse();
  st.active = v;
  if (!v) { measureEndDrag(); resetMeasure(); }
  if (btnM) btnM.classList.toggle('on', v);
  const dom = renderer.domElement;
  dom.style.cursor = v ? 'crosshair' : 'default';
  const hint = document.getElementById('meashint');
  if (hint) hint.style.display = v ? 'block' : 'none';
}

// локальная обёртка: импорт из marker.js разрешён циклически на уровне
// модулей, но живое связывание даёт функцию без проблем
import { setMarkerActive } from './marker.js';
function setMarkerActiveFalse() { setMarkerActive(false); }

export function toggleMeasure() { setMeasureActive(!st.active); }

export function initMeasure() {
  labelEl = document.getElementById('measlabel');
  readEl = document.getElementById('measreadout');
  btnM = document.getElementById('vmeasure');
  btnR = document.getElementById('vmeasreset');
  btnS = document.getElementById('vsnap');
  if (btnM) btnM.onclick = () => toggleMeasure();
  if (btnR) btnR.onclick = () => resetMeasure();
  if (btnS) btnS.onclick = () => toggleSnap();
}
