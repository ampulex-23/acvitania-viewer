import { state, on, select, deselect, setView, readHash, setCamHash, savedCam, savedTgt, isolate, setAllVisible, toggleVisible, toggleIsolateSelected } from './state.js';
import { initScene, animate, setModelRoot, setSelOutline, frameAll, focusObject, camera, renderer, scene, controls, restoreCam, getCam, getTgt, toggleProjection, snapView, onControlsRecreated } from './scene.js';
import { initViewCube } from './viewcube.js';
import { loadModel } from './loader.js';
import { initPick } from './pick.js';
import { initMeasure, frame as measureFrame, measureActive, setMeasureActive, toggleMeasure, resetMeasure } from './measure.js';
import { initMarker, markerActive, setMarkerActive, toggleMarker, frame as markerFrame } from './marker.js';
import { initCompass, compassFrame } from './compass.js';
import { initTree, renderTree, expandAll, collapseAll } from './tree.js';
import { initInspector } from './inspector.js';
import { initLiveEdit } from './liveedit.js';

const viewEl = document.getElementById('view');
const hud = document.getElementById('hud');
addEventListener('error', e => { hud.textContent = 'ERR: ' + e.message; });
addEventListener('unhandledrejection', e => { hud.textContent = 'ERR: ' + e.reason; });

initScene(viewEl);

// навигационный куб FBLRTB: snap ракурса на ортогональные направления.
// клик по грани — камера встаёт по этой оси от target на той же дистанции;
// up: +Z для боковых, +Y (норд вверх экрана) для верха/низа
const vcube = initViewCube(document.getElementById('vcube'), dir => {
  snapView(dir);   // hash запишется по событию end в конце анимации
});
animate(() => { vcube.update(camera); measureFrame(); markerFrame(); compassFrame(); });

// переключение проекции перспектива/изометрия — иконочная кнопка:
// иконка показывает режим, в который переключит клик
const SVG_PERSP = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M3 13 L6.5 3.5 L9.5 3.5 L13 13 Z"/><line x1="4.5" y1="10" x2="11.5" y2="10"/><line x1="5.7" y1="7" x2="10.3" y2="7"/></svg>';
const SVG_ISO = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M8 2 L13.5 5 L13.5 11 L8 14 L2.5 11 L2.5 5 Z"/><line x1="8" y1="8" x2="13.5" y2="5"/><line x1="8" y1="8" x2="2.5" y2="5"/><line x1="8" y1="8" x2="8" y2="14"/></svg>';
const bProj = document.getElementById('projtoggle');
const setProjIcon = ortho => {
  bProj.innerHTML = ortho ? SVG_ISO : SVG_PERSP;
  bProj.title = ortho
    ? 'проекция: изометрия — клик переключит на перспективу'
    : 'проекция: перспектива — клик переключит на изометрию';
};
setProjIcon(false);
bProj.onclick = () => setProjIcon(toggleProjection());
initPick(renderer.domElement, camera);
initMeasure();
initMarker();
initCompass(document.getElementById('compass'));
initTree();
initInspector();
initLiveEdit(viewEl, { scene, camera, controls });

// parts.json — агрегат bom+meta+joints; без него работаем по именам нод
try {
  const r = await fetch('./data/parts.json', { cache: 'no-store' });
  if (r.ok) state.parts = (await r.json()).parts;
} catch { /* offline-первый запуск */ }

// режим вида
document.querySelectorAll('#segview button').forEach(b => {
  b.onclick = () => setView(b.dataset.v);
});
document.getElementById('camreset').onclick = () => {
  frameAll();
  setCamHash(camera.position, controls.target);
};
// сохраняем ракурс при отпускании мыши — переживает reload
const attachCamHash = c => c.addEventListener('end', () => setCamHash(camera.position, c.target));
attachCamHash(controls);
onControlsRecreated(attachCamHash);

// тулбар деталей
const bIso = document.getElementById('isolate');
const bZoom = document.getElementById('zoomsel');
document.getElementById('showall').onclick = () => setAllVisible(true);
document.getElementById('hideall').onclick = () => setAllVisible(false);
bIso.onclick = () => toggleIsolateSelected();
bZoom.onclick = () => { if (state.selected) focusObject(state.nodes.get(state.selected)); };
document.getElementById('expandall').onclick = () => expandAll();
document.getElementById('collapseall').onclick = () => collapseAll();
// состояние кнопок следует за моделью: изоляция подсвечена, зум неактивен без выбора
function syncToolbar() {
  bIso.classList.toggle('on', state.isolated);
  bIso.querySelector('i').textContent = state.isolated ? 'снять' : 'изолир.';
  bZoom.disabled = !state.selected;
  bIso.disabled = !state.isolated && !state.selected;
}
on(() => syncToolbar());
syncToolbar();

// шорткаты как в КАД: F — зум к выбранному, I — изоляция, H — скрыть/показать,
// Esc — снять изоляцию, затем выбор. Не работают из поля фильтра.
addEventListener('keydown', ev => {
  if (ev.target.tagName === 'INPUT' || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const k = ev.key.toLowerCase();
  if (k === 'escape') {
    if (measureActive()) setMeasureActive(false);
    else if (markerActive()) setMarkerActive(false);
    else if (state.isolated) toggleIsolateSelected();
    else deselect();
  } else if (k === 'm' || k === 'ь') {
    toggleMeasure();
  } else if (k === 'p' || k === 'з') {
    toggleMarker();
  } else if ((k === 'f' || k === 'а') && state.selected) {
    focusObject(state.nodes.get(state.selected));
  } else if (k === 'i' || k === 'ш') {
    toggleIsolateSelected();
  } else if ((k === 'h' || k === 'р') && state.selected) {
    toggleVisible(state.selected);
  }
});

let firstLoad = true;
async function reload() {
  const sel = state.selected;
  const keepCam = !firstLoad;               // при смене вида держим ракурс
  const prevCam = keepCam ? getCam() : null;
  const prevTgt = keepCam ? getTgt() : null;
  const root = await loadModel(state.viewMode);
  setModelRoot(root, !keepCam);             // frameAll только при первом
  if (keepCam) restoreCam(prevCam, prevTgt);
  else if (savedCam && savedTgt) restoreCam(savedCam, savedTgt);
  firstLoad = false;
  document.querySelectorAll('#segview button').forEach(b =>
    b.classList.toggle('on', b.dataset.v === state.viewMode));
  renderTree();
  if (sel && state.nodes.has(sel)) select(sel);   // выбор переживает смену вида
  else if (sel) deselect();
  applySelOutline();
}

function applySelOutline() {
  setSelOutline(state.selected ? state.nodes.get(state.selected) : null);
}
on(what => { if (what === 'select') applySelOutline(); });
on(what => { if (what === 'view') reload(); });

// старт: URL-hash → вид и выбор
const h = readHash();

await reload();
if (h.part && state.nodes.has(h.part)) select(h.part);
window.__dbg = { state, scene, camera, renderer, controls, select, isolate, setAllVisible };
