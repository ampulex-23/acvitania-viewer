import * as THREE from 'three';
import { state, select, deselect, setCamHash } from './state.js';
import { setHover, focusObject, camera, controls } from './scene.js';
import { measureClick, measureActive } from './measure.js';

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
  return o ? { id: o.name, point: hits[0].point.clone() } : null;
}

export function initPick(dom, _cam0) {
  // camera — live binding из scene.js: при переключении проекции
  // (перспектива/изометрия) активная камера подменяется, пик следует сам
  let down = null;
  dom.addEventListener('pointermove', ev => {
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    const id = hit ? hit.id : null;
    if (id !== state.hovered) {
      state.hovered = id;
      const h = id ? state.nodes.get(id) : null;
      setHover(id === state.selected ? null : h); // зелёный — только невыбранные
      const hud = document.getElementById('hud');
      if (hud) hud.textContent = id || '';
    }
    if (!measureActive()) dom.style.cursor = id ? 'pointer' : 'default';
  });
  dom.addEventListener('pointerdown', ev => { down = [ev.clientX, ev.clientY]; });
  dom.addEventListener('pointerup', ev => {
    if (!down) return;
    const moved = Math.hypot(ev.clientX - down[0], ev.clientY - down[1]);
    down = null;
    if (moved > 5) return;               // это был drag, не клик
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    if (measureActive()) {
      // режим рулетки: клик ставит точку, выбор не трогаем
      if (hit) measureClick(hit.point);
      return;
    }
    if (hit) select(hit.id); else deselect();
  });
  dom.addEventListener('dblclick', ev => {
    if (measureActive()) return;
    ev.__cam = camera;
    const hit = pickAt(ev, dom);
    if (hit) {
      select(hit.id); focusObject(state.nodes.get(hit.id));
      setCamHash(camera.position, controls.target);
    }
  });
}
