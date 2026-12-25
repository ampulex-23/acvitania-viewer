import * as THREE from 'three';
import { state, select, deselect, setCamHash } from './state.js';
import { setHover, focusObject, camera, controls } from './scene.js';
import { measureClick, measureActive, measureGrabTest, measureStartDrag, measureDrag, measureEndDrag, measureDragging } from './measure.js';
import { markerClick, markerActive } from './marker.js';

const ray = new THREE.Raycaster();
const ptr = new THREE.Vector2();

function pickAt(ev, dom) {
  const r = dom.getBoundingClientRect();
  ptr.set(((ev.clientX - r.left) / r.width) * 2 - 1,
          -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ptr, ev.__cam);
  // видимость эффективная, а не флаг самого меша: скрытие узлов идёт на
  // уровне группы, дочерние меши сохраняют visible=true и перехватывают
  // рейкаст скрытого пирога/слоёв
  const vis = o => { while (o) { if (!o.visible) return false; o = o.parent; } return true; };
  const hits = ray.intersectObjects([...state.nodes.values()], true)
    .filter(h => vis(h.object));
  if (!hits.length) return null;
  let o = hits[0].object;
  while (o && !state.nodes.has(o.name)) o = o.parent;
  if (!o) return null;
  // нормаль грани в мировых координатах — какая поверхность кликнута
  let nrm = null;
  if (hits[0].face) {
    nrm = hits[0].face.normal.clone();
    nrm.transformDirection(hits[0].object.matrixWorld);
  }
  return { id: o.name, point: hits[0].point.clone(), normal: nrm, object: hits[0].object };
}

export function initPick(dom, _cam0) {
  // camera — live binding из scene.js: при переключении проекции
  // (перспектива/изометрия) активная камера подменяется, пик следует сам
  let down = null;
  dom.addEventListener('pointermove', ev => {
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    if (measureDragging()) { measureDrag(hit, ev, dom); return; }
    const id = hit ? hit.id : null;
    if (id !== state.hovered) {
      state.hovered = id;
      const h = id ? state.nodes.get(id) : null;
      setHover(id === state.selected ? null : h); // зелёный — только невыбранные
      const hud = document.getElementById('hud');
      if (hud) hud.textContent = id || '';
    }
    if (!measureActive() && !markerActive()) dom.style.cursor = id ? 'pointer' : 'default';
  });
  dom.addEventListener('pointerdown', ev => {
    down = [ev.clientX, ev.clientY];
    if (measureActive()) {
      ev.__cam = camera;
      const gi = measureGrabTest(ev, dom);
      if (gi >= 0) measureStartDrag(gi);
    }
  });
  dom.addEventListener('pointerup', ev => {
    if (!down) return;
    const moved = Math.hypot(ev.clientX - down[0], ev.clientY - down[1]);
    down = null;
    if (measureEndDrag()) return;        // отпустили перетаскиваемый маркер
    if (moved > 5) return;               // это был drag, не клик
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    if (measureActive()) {
      // режим рулетки: клик ставит точку (со снэпом на вершины), выбор не трогаем
      if (hit) measureClick(hit, ev, dom);
      return;
    }
    if (markerActive()) {
      // режим маркера: клик копирует контекст-пакет в буфер, выбор не трогаем
      if (hit) markerClick(hit);
      return;
    }
    if (hit) select(hit.id); else deselect();
  });
  dom.addEventListener('dblclick', ev => {
    if (measureActive() || markerActive()) return;
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    if (hit) {
      select(hit.id); focusObject(state.nodes.get(hit.id));
      setCamHash(camera.position, controls.target);
    }
  });
}
