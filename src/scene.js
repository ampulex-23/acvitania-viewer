import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { OutlinePass } from 'three/addons/postprocessing/OutlinePass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { FXAAShader } from 'three/addons/shaders/FXAAShader.js';

export let renderer, scene, camera, controls, composer;
let outlineHover, outlineSel, fxaa, viewEl, renderPass;
let persp = null, ortho = null, isOrtho = false;
const ctrlHooks = [];

function makeControls() {
  controlsUp = camera.up.clone();
  const c = new OrbitControls(camera, renderer.domElement);
  c.enableDamping = true;
  c.dampingFactor = 0.08;
  c.maxDistance = 250;
  c.minDistance = 0.3;
  return c;
}

// OrbitControls запечатывает up-ось в замыкании при создании (r160),
// поэтому для вида сверху/снизу (up=+Y вместо +Z) контролы надо
// пересоздать — иначе орбита вращается не вокруг той оси
function recreateControls() {
  const tgt = controls.target.clone();
  controls.dispose();
  controls = makeControls();
  controls.target.copy(tgt);
  controls.update();
  ctrlHooks.forEach(fn => fn(controls));
}
export function onControlsRecreated(fn) { ctrlHooks.push(fn); }

// snap ракурса вдоль мирового направления (клик по навкубу) с плавным
// переходом: позиция и up-вектор интерполируются, контролы на время
// анимации отключаются. up=+Y только для почти вертикальных взглядов —
// диагональные ракурсы (рёбра/вершины куба) держат up=+Z
let camAnim = null;
let controlsUp = new THREE.Vector3(0, 0, 1);

export function snapView(dir) {
  const d = new THREE.Vector3(...dir).normalize();
  const up = Math.abs(d.z) > 0.9
    ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
  const dist = camera.position.distanceTo(controls.target);
  const toPos = controls.target.clone().addScaledVector(d, dist);
  camAnim = {
    t0: performance.now(), dur: 350,
    fromPos: camera.position.clone(), toPos,
    fromUp: camera.up.clone(), toUp: up,
    tgt: controls.target.clone(),
  };
  controls.enabled = false;
}

function stepCamAnim(now) {
  const k = Math.min((now - camAnim.t0) / camAnim.dur, 1);
  // smootherstep: мягкий разгон и точная остановка без дёрганья
  const e = k * k * k * (k * (k * 6 - 15) + 10);
  camera.position.lerpVectors(camAnim.fromPos, camAnim.toPos, e);
  camera.up.lerpVectors(camAnim.fromUp, camAnim.toUp, e).normalize();
  camera.lookAt(camAnim.tgt);
  if (k < 1) return;
  camera.position.copy(camAnim.toPos);
  camera.up.copy(camAnim.toUp);
  camera.lookAt(camAnim.tgt);
  controls.enabled = true;
  if (!camera.up.equals(controlsUp)) {
    recreateControls();
  }
  controls.update();
  camAnim = null;
  // hash ракурса пишется по факту завершения перехода, а не в момент клика
  controls.dispatchEvent({ type: 'end' });
}
export const modelRoot = new THREE.Group();

export function initScene(el) {
  viewEl = el;
  renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  renderer.setPixelRatio(devicePixelRatio);
  el.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  // КАД-градиент: светлый верх → темнее к низу, отделяет фон от объектов
  {
    const cnv = document.createElement('canvas');
    cnv.width = 2; cnv.height = 512;
    const g = cnv.getContext('2d');
    const grad = g.createLinearGradient(0, 0, 0, 512);
    grad.addColorStop(0, '#eef2f7');
    grad.addColorStop(0.55, '#d3dae3');
    grad.addColorStop(1, '#b9c2ce');
    g.fillStyle = grad; g.fillRect(0, 0, 2, 512);
    const tex = new THREE.CanvasTexture(cnv);
    tex.colorSpace = THREE.SRGBColorSpace;
    scene.background = tex;
  }
  scene.add(modelRoot);

  camera = new THREE.PerspectiveCamera(45, 1, 0.02, 800);
  persp = camera;
  // GLB от trimesh в Z-up (не glTF Y-up): вертикаль здания = +Z,
  // up-вектор камеры обязан быть Z, иначе орбита кренит модель
  camera.up.set(0, 0, 1);
  // метры, здание ~30×7.5×4 м: стартовый ракурс — аксонометрия спереди-сверху
  camera.position.set(36, -14, 16);

  // Свет: hemisphere + key/fill/rim + ambient — яркая КАД-студия
  scene.add(new THREE.HemisphereLight(0xffffff, 0x9aa4b0, 1.15));
  scene.add(new THREE.AmbientLight(0xffffff, 0.35));
  const key = new THREE.DirectionalLight(0xfff4e0, 2.4);
  key.position.set(1.2, 1.6, 1.0);
  const fill = new THREE.DirectionalLight(0xd8e4ff, 1.3);
  fill.position.set(-1.4, 0.8, -1.0);
  const rim = new THREE.DirectionalLight(0xffffff, 0.9);
  rim.position.set(-0.4, -1.0, 1.2);
  scene.add(key, fill, rim);

  controls = makeControls();

  composer = new EffectComposer(renderer);
  renderPass = new RenderPass(scene, camera);
  composer.addPass(renderPass);

  outlineHover = new OutlinePass(new THREE.Vector2(1, 1), scene, camera);
  outlineHover.edgeStrength = 4; outlineHover.edgeThickness = 1;
  outlineHover.visibleEdgeColor.set(0x12a150);
  outlineHover.hiddenEdgeColor.set(0x0a6b34);
  composer.addPass(outlineHover);

  outlineSel = new OutlinePass(new THREE.Vector2(1, 1), scene, camera);
  outlineSel.edgeStrength = 6; outlineSel.edgeThickness = 1.5;
  outlineSel.visibleEdgeColor.set(0x0e7fd8);
  outlineSel.hiddenEdgeColor.set(0x084e86);
  composer.addPass(outlineSel);

  composer.addPass(new OutputPass());
  fxaa = new ShaderPass(FXAAShader);
  composer.addPass(fxaa);

  addEventListener('resize', resize);
  resize();
}

function resize() {
  const w = viewEl.clientWidth, h = viewEl.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h);
  composer.setSize(w, h);
  const aspect = w / h;
  if (camera.isPerspectiveCamera) {
    camera.aspect = aspect;
  } else if (ortho) {
    syncOrthoFrustum(aspect);
  }
  camera.updateProjectionMatrix();
  fxaa.material.uniforms.resolution.value.set(1 / w, 1 / h);
}

// орто-фрустум: полувысота подгоняется так, чтобы при том же ракурсе
// масштаб совпадал с перспективным (по дистанции до target)
function syncOrthoFrustum(aspect) {
  if (!ortho) return;
  const dist = ortho.position.distanceTo(controls.target);
  const halfH = dist * Math.tan((persp.fov / 2) * Math.PI / 180);
  const a = aspect || (viewEl.clientWidth / Math.max(viewEl.clientHeight, 1));
  ortho.top = halfH; ortho.bottom = -halfH;
  ortho.right = halfH * a; ortho.left = -halfH * a;
}

// переключение перспектива/изометрия: ракурс и дистанция сохраняются,
// composer-проходы получают активную камеру
export function toggleProjection() {
  const prev = camera;
  if (!isOrtho) {
    if (!ortho) {
      ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, prev.near, prev.far);
    }
    ortho.position.copy(prev.position);
    ortho.quaternion.copy(prev.quaternion);
    ortho.up.copy(prev.up);
    ortho.near = prev.near; ortho.far = prev.far;
    ortho.zoom = 1;
    camera = ortho;
    isOrtho = true;
  } else {
    persp.position.copy(prev.position);
    persp.quaternion.copy(prev.quaternion);
    persp.up.copy(prev.up);
    camera = persp;
    isOrtho = false;
  }
  controls.object = camera;
  renderPass.camera = camera;
  outlineHover.renderCamera = camera;
  outlineSel.renderCamera = camera;
  resize();
  controls.update();
  return isOrtho;
}
export function orthoActive() { return isOrtho; }

export function animate(cb) {
  requestAnimationFrame(() => animate(cb));
  if (camAnim) stepCamAnim(performance.now());
  else controls.update();
  if (cb) cb();
  composer.render();
}

export function setModelRoot(obj, frame = true) {
  modelRoot.clear();
  modelRoot.add(obj);
  if (frame) frameAll();
}

// Восстановить ракурс орбиты (персистентность/переключение видов)
export function restoreCam(pos, tgt) {
  camera.position.set(pos[0], pos[1], pos[2]);
  controls.target.set(tgt[0], tgt[1], tgt[2]);
  controls.update();
}
export function getCam() {
  return [camera.position.x, camera.position.y, camera.position.z];
}
export function getTgt() {
  return [controls.target.x, controls.target.y, controls.target.z];
}

export function frameAll() {
  const box = new THREE.Box3().setFromObject(modelRoot);
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3());
  const r = box.getSize(new THREE.Vector3()).length() / 2;
  fitTo(c, r);
}

// Плавный fit камеры на сферу (центр, радиус)
export function fitTo(center, radius, obj) {
  const r = Math.max(radius, 0.5);
  const dir = camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(center);
  camera.position.copy(center).addScaledVector(dir, r * 2.6);
  camera.near = Math.max(r / 500, 0.02); camera.far = r * 40 + 200;
  if (camera.isOrthographicCamera) syncOrthoFrustum();
  camera.updateProjectionMatrix();
}

export function focusObject(obj) {
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  fitTo(box.getCenter(new THREE.Vector3()),
        box.getSize(new THREE.Vector3()).length() / 2);
}

// зум к набору объектов (группа/подгруппа дерева) — union бокс видимых
export function focusObjects(objs) {
  const box = new THREE.Box3();
  let any = false;
  for (const o of objs) {
    if (!o.visible) continue;
    box.expandByObject(o);
    any = true;
  }
  if (!any || box.isEmpty()) return;
  fitTo(box.getCenter(new THREE.Vector3()),
        box.getSize(new THREE.Vector3()).length() / 2);
}

export function setHover(obj) { outlineHover.selectedObjects = obj ? [obj] : []; }
export function setSelOutline(obj) { outlineSel.selectedObjects = obj ? [obj] : []; }
export function raycastTargets() { return modelRoot.children; }
