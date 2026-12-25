import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { state } from './state.js';

const gltf = new GLTFLoader();
const URLS = {
  full: './data/building.glb',
};

// Загрузить GLB режима; вернуть Group с детьми = ноды деталей.
// Имена нод GLB = part id (build_glb node_name=name).
export async function loadModel(mode) {
  // cache-bust: браузер иначе держит старый GLB после пересборки
  const url = URLS[mode] + '?v=' + Date.now();
  const g = await gltf.loadAsync(url + (url.includes('?') ? '&' : '?') + 't=' + Date.now());
  const root = new THREE.Group();
  state.nodes.clear();

  // trimesh кладёт каждую деталь в отдельный нод; группируем меши по
  // part id (имя до первого '.') — каждая деталь = один selectable holder.
  // Сначала собираем меши в массив: перепривязка внутри traverse
  // мутирует children и пропускает/роняет обход.
  const meshes = [];
  g.scene.traverse(o => { if (o.isMesh) meshes.push(o); });
  const holders = new Map();
  for (const o of meshes) {
    const id = o.name.split(/[~.]/)[0];
    let h = holders.get(id);
    if (!h) { h = new THREE.Group(); h.name = id; holders.set(id, h); }
    h.add(o);
  }
  for (const [id, h] of holders) { root.add(h); state.nodes.set(id, h); }

  // acvitania GLB уже в метрах — масштаб не трогаем

  // Контекстные узлы — полупрозрачные. Материал в GLB один на все
  // меши (общий объект) — клонируем, иначе мутируем все детали.
  for (const [id, h] of state.nodes) {
    // ВК-маркеры: точки подключения физически внутри чаш/под палубой —
    // рисуем поверх всего (x-ray), иначе их никогда не видно
    if (id.startsWith('vk-')) h.traverse(o => {
      if (o.isMesh) {
        o.material = o.material.clone();
        o.material.depthTest = false;
        o.renderOrder = 999;
      }
    });
    if (id.startsWith('ctx_')) h.traverse(o => {
      if (o.isMesh) {
        o.material = o.material.clone();
        o.material.transparent = true;
        o.material.opacity = 0.45;
        o.material.color.set(0x8e99a8);   // оттенок от фона
      }
    });
  }
  return root;
}

// Детали присутствующие в текущей модели
export function presentIds() { return [...state.nodes.keys()]; }
