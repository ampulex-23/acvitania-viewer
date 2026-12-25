// Маркер: клик по поверхности → в буфер обмена пакет для передачи в чат:
// паспорт детали + координаты точки + нормаль поверхности + скриншот вида.
// UX как у рулетки: режим включается кнопкой тулбара (подсвечена) или шорткатом P,
// курсор — перекрестие; каждый клик ставит маркер и копирует контекст.
// Esc или повторная кнопка — выход из режима, сброс маркеров — крестик в тулбаре.
// Буфер — multi-mime ClipboardItem (text/plain + image/png): куда вставлять —
// решает приёмник; на случай капризного приёмника в панели есть текст и
// раздельные кнопки копирования.
import * as THREE from 'three';
import { scene, camera, renderer } from './scene.js';

// маркеры постоянного экранного размера — как у рулетки
function worldPerPixelAt(pt) {
  const h = renderer.domElement.getBoundingClientRect().height || 800;
  if (camera.isOrthographicCamera) {
    return ((camera.top - camera.bottom) / camera.zoom) / h;
  }
  const dist = camera.position.distanceTo(pt);
  return 2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2) / h;
}

export function frame() {
  if (!grp) return;
  for (const m of grp.children) {
    const s = (7 * worldPerPixelAt(m.position)) / 0.05;  // базовый радиус 0.05 м → ~7 px
    m.scale.setScalar(Math.max(s, 1e-4));
  }
}
import { state } from './state.js';
import { setMeasureActive } from './measure.js';

const COL = 0xb048f0;          // фиолетовый — не пересекается с рулеткой/outline
const st = { active: false, pts: [] };
let grp = null;
let btnM, btnR, panelEl, toastEl;

function makeMarker() {
  const s = new THREE.Mesh(
    new THREE.SphereGeometry(0.05, 20, 14),
    new THREE.MeshBasicMaterial({ color: COL, depthTest: false }));
  s.renderOrder = 999;
  return s;
}

function rebuild() {
  if (grp) { scene.remove(grp); grp = null; }
  if (btnR) btnR.style.display = st.pts.length ? '' : 'none';
  if (!st.pts.length) return;
  grp = new THREE.Group();
  for (const p of st.pts) {
    const m = makeMarker();
    m.position.copy(p.point);
    grp.add(m);
  }
  scene.add(grp);
}

function fmt(v) { return v.toFixed(3).replace('.', ','); }

// пакет контекста — markdown, который пользователь вставит в чат с Devin
function buildText(hit) {
  const part = state.parts[hit.id];
  const lines = [];
  lines.push('**Маркер из вьюера Аквитания**');
  lines.push(`- деталь: \`${hit.id}\`${part?.label ? ' — ' + part.label : ''}`);
  if (part?.grp) lines.push(`- группа: ${part.grp.join(' / ')}`);
  lines.push(`- точка клика, м: x ${fmt(hit.point.x)}, y ${fmt(hit.point.y)}, z ${fmt(hit.point.z)}`);
  if (hit.normal) {
    lines.push(`- нормаль поверхности: (${fmt(hit.normal.x)}, ${fmt(hit.normal.y)}, ${fmt(hit.normal.z)})`);
  }
  if (part?.material) lines.push(`- материал: ${part.material}`);
  if (part?.doc) {
    lines.push('');
    lines.push('Паспорт детали:');
    lines.push(part.doc.replace(/^# /, '### '));
  }
  lines.push('');
  lines.push('Скриншот вида с этим же текстом — в изображении буфера обмена.');
  return lines.join('\n');
}

function shotCanvas() {
  // синхронный рендер + чтение в одном тике — preserveDrawingBuffer не нужен
  renderer.render(scene, camera);
  return renderer.domElement;
}

// скриншот + текст контекста в одном изображении: текстовый блок под видом.
// гарантия one-paste: даже если приёмник буфера берёт только image/png,
// весь контекст читается прямо со скриншота
function compositeShot(text) {
  const view = shotCanvas();
  const lines = [];
  for (const raw of text.split('\n')) {
    // перенос длинных строк ~95 символов
    let s2 = raw;
    while (s2.length > 95) { lines.push(s2.slice(0, 95)); s2 = s2.slice(95); }
    lines.push(s2);
  }
  const lh = 15, pad = 8;
  const th = lines.length * lh + pad * 2;
  const c = document.createElement('canvas');
  c.width = view.width;
  c.height = view.height + th;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.drawImage(view, 0, 0);
  ctx.fillStyle = '#f5f0fa';
  ctx.fillRect(0, view.height, c.width, th);
  ctx.strokeStyle = '#b048f0';
  ctx.beginPath(); ctx.moveTo(0, view.height + 0.5); ctx.lineTo(c.width, view.height + 0.5); ctx.stroke();
  ctx.fillStyle = '#2b323b';
  ctx.font = '11px monospace';
  ctx.textBaseline = 'top';
  lines.forEach((ln, i) => ctx.fillText(ln, pad, view.height + pad + i * lh));
  return c;
}

async function copyPack(text) {
  const canvas = compositeShot(text);
  const pngBlob = await new Promise(r => canvas.toBlob(r, 'image/png'));
  const txtBlob = new Blob([text], { type: 'text/plain' });
  try {
    await navigator.clipboard.write([
      new ClipboardItem({ 'text/plain': txtBlob, 'image/png': pngBlob })
    ]);
    return 'both';
  } catch {
    // multi-mime не взлетел (firefox и пр.) — хотя бы текст
    try {
      await navigator.clipboard.writeText(text);
      return 'text';
    } catch { return null; }
  }
}

export async function copyMarkerImage() {
  const ta = panelEl?.querySelector('textarea');
  const canvas = compositeShot(ta?.value || '');
  const pngBlob = await new Promise(r => canvas.toBlob(r, 'image/png'));
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': pngBlob })]);
}

function toast(msg) {
  if (!toastEl) return;
  toastEl.textContent = msg;
  toastEl.style.display = 'block';
  clearTimeout(toastEl.__t);
  toastEl.__t = setTimeout(() => { toastEl.style.display = 'none'; }, 2600);
}

function showPanel(text) {
  if (!panelEl) return;
  panelEl.style.display = 'block';
  const ta = panelEl.querySelector('textarea');
  if (ta) ta.value = text;
}

// клик в режиме маркера: hit = { id, point, normal } из pick
export async function markerClick(hit) {
  if (!st.active) return false;
  st.pts.push(hit);
  rebuild();
  const text = buildText(hit);
  showPanel(text);
  const res = await copyPack(text);
  toast(res === 'both' ? `маркер: ${hit.id} — текст+скриншот в буфере`
        : res === 'text' ? `маркер: ${hit.id} — в буфере только текст (скриншот — кнопкой в панели)`
        : `маркер: ${hit.id} — буфер недоступен, текст в панели справа внизу`);
  return true;
}

export function markerActive() { return st.active; }

export function resetMarkers() {
  st.pts = [];
  rebuild();
  if (panelEl) panelEl.style.display = 'none';
}

export function setMarkerActive(v) {
  if (v) setMeasureActive(false);   // режимы взаимоисключающие
  st.active = v;
  if (!v) resetMarkers();
  if (btnM) btnM.classList.toggle('on', v);
  const dom = renderer.domElement;
  if (v) dom.style.cursor = 'crosshair';
  else dom.style.cursor = 'default';
  const hint = document.getElementById('markerhint');
  if (hint) hint.style.display = v ? 'block' : 'none';
}

export function toggleMarker() { setMarkerActive(!st.active); }

export function copyMarkerText() {
  const ta = panelEl?.querySelector('textarea');
  if (ta?.value) navigator.clipboard.writeText(ta.value);
}

export function initMarker() {
  btnM = document.getElementById('vmarker');
  btnR = document.getElementById('vmarkerreset');
  panelEl = document.getElementById('markerpanel');
  toastEl = document.getElementById('markertoast');
  if (btnM) btnM.onclick = () => toggleMarker();
  if (btnR) btnR.onclick = () => resetMarkers();
  const bTxt = document.getElementById('markercopytext');
  const bImg = document.getElementById('markercopyimg');
  const bClose = document.getElementById('markerclose');
  if (bTxt) bTxt.onclick = () => { copyMarkerText(); toast('текст контекста скопирован'); };
  if (bImg) bImg.onclick = async () => { await copyMarkerImage(); toast('скриншот скопирован'); };
  if (bClose) bClose.onclick = () => { panelEl.style.display = 'none'; };
}
