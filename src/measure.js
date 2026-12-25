// Рулетка: два клика по поверхностям → расстояние между точками.
// UX как в КАД: режим включается кнопкой тулбара (подсвечена) или шорткатом M,
// курсор — перекрестие; первый клик ставит точку A, второй — точку B и
// размерную линию с числом; третий клик начинает новое измерение.
// Esc или повторная кнопка — выход из режима, сброс — крестик в тулбаре.
import * as THREE from 'three';
import { scene, camera, renderer } from './scene.js';
import { setMarkerActive } from './marker.js';

const COL = 0xff7a18;          // оранжевый размерный — не пересекается с outline
const st = { active: false, pts: [] };
let grp = null;                // группа маркеров/линии в сцене
let labelEl, readEl, btnM, btnR;

function fmtMM(v) {
  return Math.round(Math.abs(v) * 1000).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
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
    // кольцо-ориентир смотрит на камеру — обновляется в frame()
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

// проекция 3D-мidpoint в экран — позиция floating label'а и вращение колец
const _v = new THREE.Vector3();
export function frame() {
  if (!grp) return;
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
export function measureClick(point) {
  if (!st.active) return false;
  if (st.pts.length === 2) st.pts = [];   // третий клик — новое измерение
  st.pts.push(point.clone());
  rebuild();
  return true;
}

export function measureActive() { return st.active; }

export function resetMeasure() {
  st.pts = [];
  rebuild();
}

export function setMeasureActive(v) {
  if (v) setMarkerActive(false);   // режимы взаимоисключающие
  st.active = v;
  if (!v) resetMeasure();
  if (btnM) btnM.classList.toggle('on', v);
  const dom = renderer.domElement;
  dom.style.cursor = v ? 'crosshair' : 'default';
  const hint = document.getElementById('meashint');
  if (hint) hint.style.display = v ? 'block' : 'none';
}

export function toggleMeasure() { setMeasureActive(!st.active); }

export function initMeasure() {
  labelEl = document.getElementById('measlabel');
  readEl = document.getElementById('measreadout');
  btnM = document.getElementById('vmeasure');
  btnR = document.getElementById('vmeasreset');
  if (btnM) btnM.onclick = () => toggleMeasure();
  if (btnR) btnR.onclick = () => resetMeasure();
}
