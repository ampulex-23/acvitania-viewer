import * as THREE from 'three';

// Навигационный куб FBLRTB — классика CAD/Blender: маленький рендерер
// поверх вьюпорта, куб вращается зеркально основной камере, клик по
// грани — snap ракурса на ортогональное направление. Оси мировые Z-up:
// +x=R (восток), -x=L, +y=B (норд), -y=F (юг/фасад), +z=T, -z=B(ottom).

// dir — внешняя нормаль грани; up — направление «верха» буквы на грани.
// куб собирается из отдельных плоскостей, а не BoxGeometry: у бокса
// UV на минусовых гранях зеркальны, буквы выворачивает
const FACES = [
  { dir: [1, 0, 0], up: [0, 0, 1], letter: 'R' },
  { dir: [-1, 0, 0], up: [0, 0, 1], letter: 'L' },
  { dir: [0, 1, 0], up: [0, 0, 1], letter: 'B' },
  { dir: [0, -1, 0], up: [0, 0, 1], letter: 'F' },
  { dir: [0, 0, 1], up: [0, 1, 0], letter: 'T' },
  { dir: [0, 0, -1], up: [0, 1, 0], letter: 'B' },
];

function faceTexture(letter) {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#e9edf3';
  g.fillRect(0, 0, 128, 128);
  g.strokeStyle = '#aab4c0';
  g.lineWidth = 6;
  g.strokeRect(3, 3, 122, 122);
  g.fillStyle = '#4a5561';
  g.font = '600 64px system-ui, sans-serif';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.fillText(letter, 64, 70);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export function initViewCube(el, onSnap) {
  const SIZE = 110;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(devicePixelRatio);
  renderer.setSize(SIZE, SIZE);
  el.appendChild(renderer.domElement);
  renderer.domElement.style.cursor = 'pointer';

  const scene = new THREE.Scene();
  scene.add(new THREE.AmbientLight(0xffffff, 1.4));
  const key = new THREE.DirectionalLight(0xffffff, 1.2);
  key.position.set(1, 1, 2);
  scene.add(key);

  const cam = new THREE.OrthographicCamera(-1.5, 1.5, 1.5, -1.5, 0.1, 10);
  cam.position.set(0, 0, 4);
  cam.lookAt(0, 0, 0);

  const S = 1.7; // ребро куба
  const grp = new THREE.Group();
  const mats = [];
  const planes = [];
  FACES.forEach(f => {
    const n = new THREE.Vector3(...f.dir);
    const up = new THREE.Vector3(...f.up);
    const right = new THREE.Vector3().crossVectors(up, n).normalize();
    const m = new THREE.Matrix4().makeBasis(right, up.clone(), n.clone());
    const mat = new THREE.MeshLambertMaterial({
      map: faceTexture(f.letter), emissive: 0x000000,
    });
    mats.push(mat);
    const p = new THREE.Mesh(new THREE.PlaneGeometry(S, S), mat);
    p.quaternion.setFromRotationMatrix(m);
    p.position.copy(n).multiplyScalar(S / 2);
    p.userData.faceIdx = mats.length - 1;
    grp.add(p);
    planes.push(p);
  });
  // рёбра куба — лёгкая рамка для читаемости поворота
  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(S, S, S)),
    new THREE.LineBasicMaterial({ color: 0x8a95a1 }));
  grp.add(edges);
  scene.add(grp);

  // кликабельные рёбра и вершины — промежуточные ракурсы, классика
  // CAD-навкубов: ребро = вид вдоль суммы двух осей, вершина = изометрия
  // по трём осям. Каждой штуке в userData.dir — ненормированное направление
  const h = S / 2;
  const hotMat = () => new THREE.MeshLambertMaterial({
    color: 0xcfd6dd, emissive: 0x000000 });
  const hotspots = [];
  function addHot(mesh, dir) {
    mesh.userData.dir = dir;
    grp.add(mesh);
    hotspots.push(mesh);
    planes.push(mesh); // единый список для raycast
  }
  // вершины: 8 углов (±1,±1,±1)
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(S * 0.12, 12, 10), hotMat());
    m.position.set(sx * h, sy * h, sz * h);
    addHot(m, [sx, sy, sz]);
  }
  // рёбра: 12 штук, каждое вдоль одной оси на стыке двух граней
  const edgeLen = S * 0.52, edgeW = S * 0.09;
  for (const fixed of ['x', 'y', 'z']) {
    const [a, b] = fixed === 'x' ? ['y', 'z'] : fixed === 'y' ? ['x', 'z'] : ['x', 'y'];
    for (const sa of [-1, 1]) for (const sb of [-1, 1]) {
      const dims = { x: edgeW, y: edgeW, z: edgeW };
      dims[fixed] = edgeLen;
      const m = new THREE.Mesh(
        new THREE.BoxGeometry(dims.x, dims.y, dims.z), hotMat());
      const pos = { x: 0, y: 0, z: 0 };
      pos[a] = sa * h; pos[b] = sb * h;
      m.position.set(pos.x, pos.y, pos.z);
      const dir = { x: 0, y: 0, z: 0 };
      dir[a] = sa; dir[b] = sb;
      addHot(m, [dir.x, dir.y, dir.z]);
    }
  }

  const ray = new THREE.Raycaster();
  const ptr = new THREE.Vector2();

  // raycast возвращает объект (грань/ребро/вершину) — у всех есть
  // userData: либо faceIdx (грань), либо dir (хотспот)
  function pickAt(ev) {
    const r = renderer.domElement.getBoundingClientRect();
    ptr.set(((ev.clientX - r.left) / r.width) * 2 - 1,
            -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ptr, cam);
    const hit = ray.intersectObjects(planes, false)[0];
    return hit ? hit.object : null;
  }
  function dirOf(obj) {
    return obj.userData.dir || FACES[obj.userData.faceIdx].dir;
  }

  let hoveredObj = null;
  renderer.domElement.addEventListener('pointermove', ev => {
    const o = pickAt(ev);
    if (o === hoveredObj) return;
    if (hoveredObj) hoveredObj.material.emissive.setHex(0x000000);
    hoveredObj = o;
    if (o) o.material.emissive.setHex(0x2a5f8f);
    renderer.domElement.style.cursor = o ? 'pointer' : 'default';
  });
  renderer.domElement.addEventListener('pointerleave', () => {
    if (hoveredObj) hoveredObj.material.emissive.setHex(0x000000);
    hoveredObj = null;
  });
  renderer.domElement.addEventListener('pointerdown', ev => {
    const o = pickAt(ev);
    if (!o) return;
    ev.stopPropagation();
    onSnap(dirOf(o));
  });

  return {
    // куб показывает ориентацию вида: поворот против камеры,
    // камера мини-сцены всегда смотрит вдоль -Z своей СК
    update(mainCam) {
      grp.quaternion.copy(mainCam.quaternion).invert();
      // up мини-камеры следует за up основной, иначе куб «отвязан» при крене
      renderer.render(scene, cam);
    },
  };
}
