// Компас в правом верхнем углу вьюпорта: роза ветров, буквы всегда
// вертикальны, позиции следуют за азимутом камеры; север — красный.
// Ориентация севера читается из src/building/site.yaml (north, град
// азимута от +Y); недоступна или 0 — дефолт +Y на север.
import * as THREE from 'three';
import { camera } from './scene.js';

let root, letters = {}, arrowN;
const R = 20.5;                  // радиус окружности букв в SVG-единицах
const CX = 32, CY = 32;
let northDeg = 0;

function svgEl(tag, attrs) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

export function initCompass(container) {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 64 64');
  svg.style.width = '100%';
  svg.style.height = '100%';

  // кольцо и тики статичны — роза симметрична, вращения не видно;
  // динамика только в позициях букв и стрелке севера
  svg.appendChild(svgEl('circle', {
    cx: CX, cy: CY, r: 30, fill: 'rgba(245,247,250,.88)',
    stroke: '#c9d1dc', 'stroke-width': 1.2 }));
  svg.appendChild(svgEl('circle', {
    cx: CX, cy: CY, r: 26, fill: 'none',
    stroke: '#dde3ea', 'stroke-width': 0.8 }));

  // тики: длинные кардинальные, короткие под 45°
  for (let i = 0; i < 8; i++) {
    const a = i * 45 * Math.PI / 180;
    const main = i % 2 === 0;
    const r1 = main ? 22.5 : 24.2, r2 = 26.8;
    svg.appendChild(svgEl('line', {
      x1: CX + r1 * Math.sin(a), y1: CY - r1 * Math.cos(a),
      x2: CX + r2 * Math.sin(a), y2: CY - r2 * Math.cos(a),
      stroke: main ? '#7c8794' : '#b6bfca',
      'stroke-width': main ? 1.4 : 1,
      'stroke-linecap': 'round' }));
  }

  // стрелка севера: красный указатель-треугольник + тонкий хвост
  arrowN = svgEl('g', {});
  const tri = svgEl('path', {
    d: `M ${CX} ${CY - 17.5} L ${CX - 3.4} ${CY - 8.5} L ${CX + 3.4} ${CY - 8.5} Z`,
    fill: '#e1484d' });
  const tail = svgEl('line', {
    x1: CX, y1: CY - 9, x2: CX, y2: CY + 8,
    stroke: '#e1484d', 'stroke-width': 1.6, 'stroke-linecap': 'round',
    opacity: 0.85 });
  arrowN.append(tail, tri);
  svg.appendChild(arrowN);

  // буквы — позиции обновляются каждый кадр, сами остаются вертикальными
  for (const [ch, col, w] of [['N', '#e1484d', 700], ['E', '#5b6774', 600],
                              ['S', '#5b6774', 600], ['W', '#5b6774', 600]]) {
    const t = svgEl('text', {
      'text-anchor': 'middle', 'dominant-baseline': 'central',
      'font-size': ch === 'N' ? 11 : 9.5, 'font-weight': w,
      'font-family': '"Segoe UI", system-ui, sans-serif', fill: col });
    t.textContent = ch;
    letters[ch] = t;
    svg.appendChild(t);
  }

  // центральная точка
  svg.appendChild(svgEl('circle', { cx: CX, cy: CY, r: 1.8, fill: '#7c8794' }));

  container.appendChild(svg);
  root = container;

  // азимут севера из site.yaml — живой источник, без пересборки
  fetch('../src/building/site.yaml', { cache: 'no-store' })
    .then(r => r.ok ? r.text() : '')
    .then(txt => {
      const m = txt.match(/^\s*north:\s*(-?[\d.]+)/m);
      if (m) northDeg = parseFloat(m[1]);
    })
    .catch(() => {});
}

// углы сторон света по азимуту (° по часовой от севера, вид сверху)
const CARDINALS = { N: 0, E: 90, S: 180, W: 270 };

export function compassFrame() {
  if (!root) return;
  // ψ — азимут взгляда камеры в плане: atan2(fx, fy), +y = север при north 0
  const dir = camera.getWorldDirection(new THREE.Vector3());
  if (Math.abs(dir.x) < 1e-9 && Math.abs(dir.y) < 1e-9) return;   // взгляд вертикально
  const psi = Math.atan2(dir.x, dir.y) * 180 / Math.PI;

  for (const [ch, base] of Object.entries(CARDINALS)) {
    // относительный bearing стороны на экране; позиция по кругу от верха
    const beta = (base + northDeg - psi) * Math.PI / 180;
    letters[ch].setAttribute('x', CX + R * Math.sin(beta));
    letters[ch].setAttribute('y', CY - R * Math.cos(beta) + (ch === 'N' ? 0.5 : 0));
    if (ch === 'N') {
      arrowN.setAttribute('transform',
        `rotate(${base + northDeg - psi} ${CX} ${CY})`);
    }
  }
}
