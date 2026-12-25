import { state, select, on } from './state.js';

const infoEl = document.getElementById('tabinfo');
const paramsEl = document.getElementById('tabparams');
const jointsEl = document.getElementById('tabjoints');
const TABS = { info: infoEl, params: paramsEl, joints: jointsEl };

const TYPE_RU = {
  weld_saddle: 'седловой шов', weld_butt: 'стыковой шов', weld_fillet: 'угловой шов',
  weld_boss: 'бобышка/штуцер', flange_bolted: 'фланец болтовой', slip_joint: 'скользящая посадка',
  loose_seat: 'свободная укладка', clamped: 'хомут/прижим', threaded: 'резьба',
  anchor: 'анкер', purchased: 'покупной узел',
};

export function initInspector() {
  document.querySelectorAll('.tabs button').forEach(b => {
    b.onclick = () => {
      document.querySelectorAll('.tabs button').forEach(x => x.classList.toggle('on', x === b));
      for (const [k, el] of Object.entries(TABS))
        el.style.display = k === b.dataset.t ? '' : 'none';
    };
  });
  on(what => { if (what === 'select' || what === 'view') render(); });
}

function kv(pairs) {
  const rows = pairs.filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('');
  return `<table class="kv">${rows}</table>`;
}
const esc = s => String(s).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));

// Мини-рендер markdown детали: # заголовок, абзацы, **жирный**
function mdToHtml(md) {
  const esc2 = s => s.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  return md.split(/\n\s*\n/).map(b => {
    b = b.trim();
    if (!b) return '';
    if (b.startsWith('# ')) return `<h1>${esc2(b.slice(2))}</h1>`;
    b = esc2(b).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    if (b.split('\n').every(l => l.trim().startsWith('- ')))
      return '<ul>' + b.split('\n').map(l => `<li>${l.trim().slice(2)}</li>`).join('') + '</ul>';
    return `<p>${b.split('\n').join(' ')}</p>`;
  }).join('');
}

function render() {
  const id = state.selected;
  if (!id) {
    infoEl.innerHTML = '<p class="note">выберите деталь</p>';
    paramsEl.innerHTML = ''; jointsEl.innerHTML = '';
    return;
  }
  const p = state.parts[id] || {};

  infoEl.innerHTML = p.doc
    ? `<div class="doc">${mdToHtml(p.doc)}</div>`
    : `<h3>${id}</h3><p class="note">${esc(p.label || '')}</p>`;

  if (p.kind === 'wall_panel' || p.kind === 'roof_panel') {
    // паспорт стеновой панели: марка КСП, чертёж листа, габариты
    paramsEl.innerHTML =
      `<h3>${p.mark || id}</h3>` +
      (p.drawing ? `<a href="${p.drawing}" target="_blank"><img class="ksp" src="${p.drawing}" style="width:100%;background:#fff;border:1px solid #444"></a>` : '') +
      kv([
        ['марка КСП', p.mark],
        ['лист КСП', p.ksp_page ? 'стр. ' + p.ksp_page + ' kmd_125-5 spa.pdf' : null],
        [p.kind === 'roof_panel' ? 'длина вдоль ската' : 'длина в модели', p.len_m ? p.len_m + ' м' : null],
        ...(p.kind === 'roof_panel' ? [] : [['высота в модели', p.height_m ? p.height_m + ' м' : null]]),
        ['членов в компаунде', p.members],
        ['сталь суммарно', p.steel_len_m ? p.steel_len_m + ' м.п.' : null],
        ['профиль', p.profile],
        ['материал', p.material],
      ]);
  } else if (p.kind === 'frame_truss') {
    // паспорт фермы: марка КСП, визуальный чертёж листа, ключевые размеры
    const fsmm = p.ksp_fs ? `${p.ksp_fs} мм` : null;
    paramsEl.innerHTML =
      `<h3>${p.mark || id}</h3>` +
      (p.drawing ? `<a href="${p.drawing}" target="_blank"><img class="ksp" src="${p.drawing}" style="width:100%;background:#fff;border:1px solid #444"></a>` : '') +
      kv([
        ['марка КСП', p.mark],
        ['лист КСП', p.ksp_page ? 'стр. ' + p.ksp_page + ' kmd_125-5 spa.pdf' : null],
        ['длина по КСП (FS)', fsmm],
        ['высота по КСП (AH)', p.ksp_ah ? p.ksp_ah + ' мм' : null],
        ['длина в модели', p.len_m ? p.len_m + ' м' : null],
        ['членов в компаунде', p.members],
        ['сталь суммарно', p.steel_len_m ? p.steel_len_m + ' м.п.' : null],
        ['профиль', p.profile],
        ['материал', p.material],
      ]);
  } else if (p.kind === 'pool') {
    // паспорт мокрого объекта: габариты, объём, подключения ВК
    paramsEl.innerHTML =
      `<h3>${esc(p.label || id)}</h3>` +
      kv([
        ['чаша', (p.diameter_m && p.depth_m) ? `Ø${p.diameter_m}×${p.depth_m} м` : null],
        ['наполнение рабочее', p.volume_m3 ? p.volume_m3 + ' м³' : null],
        ['подвод воды', p.supply],
        ['водоотведение', p.drain],
        ['нагрев', p.heating],
        ['материал', p.material],
        ['конструктив', p.profile],
      ]);
  } else {
    paramsEl.innerHTML =
      `<h3>${id}</h3>` + kv([
        ['подсистема', p.sys], ['тип', p.kind],
        ['имя', p.label],
        ['профиль', p.profile],
        ['материал', p.material],
        ['длина', p.len_m ? p.len_m + ' м' : null],
      ]) + (p.note ? `<p class="note">${esc(p.note)}</p>` : '');
  }

  const js = p.joints || [];
  jointsEl.innerHTML = js.length ? js.map(j => `
    <div class="jcard">
      <span class="jtype">${TYPE_RU[j.type] || j.type}</span>
      <div class="jid">${esc(j.id)} <span class="st ${j.status}">${j.status}</span></div>
      <div>↔ <a data-id="${esc(j.other)}">${esc(j.other)}</a> <span class="fld">(${j.role})</span></div>
      ${j.contract_self ? `<div class="fld">контракт (${id}):</div><div class="val">${esc(j.contract_self)}</div>` : ''}
      ${j.contract_other ? `<div class="fld">контракт (${esc(j.other)}):</div><div class="val">${esc(j.contract_other)}</div>` : ''}
      ${j.rationale ? `<div class="fld">зачем так:</div><div class="val">${esc(j.rationale)}</div>` : ''}
      ${j.verify ? `<div class="fld">проверка:</div><div class="val">${esc(j.verify)}</div>` : ''}
    </div>`).join('') : '<p class="note">нет соединений в графе</p>';

  jointsEl.querySelectorAll('a[data-id]').forEach(a => {
    a.onclick = () => select(a.dataset.id);
  });
}
