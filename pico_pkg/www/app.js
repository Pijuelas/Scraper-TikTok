'use strict';

/* ══════════════════════════════════════════════════════════
   TikCurator · cliente de la Raspberry Pi Pico W
   - El backend es global (state.jsonl + changes.jsonl).
   - El navegador mezcla ambos en memoria y filtra por keyword.
   - Solo se montan MAX_CARDS iframes a la vez.
   ══════════════════════════════════════════════════════════ */

const MAX_CARDS = 3;
const VALID_STATUS = new Set(['new', 'pending', 'approved', 'rejected', 'uploaded', 'error']);
const STATUS_LABEL = {
  new: 'nuevo',
  pending: 'pendiente',
  approved: 'aprobado',
  rejected: 'descartado',
  uploaded: 'subido',
  error: 'error'
};

let records = new Map();        // id -> {id, keywords, status, views, likes}
let changesCount = 0;           // nº de líneas en changes.jsonl al cargar
let actioned = new Set();       // ids accionados en esta sesión (se ocultan)
let cards = new Map();          // id -> elemento DOM (para no recrear iframes)
let saving = false;

const $ = (id) => document.getElementById(id);

/* ── utilidades ─────────────────────────────────────────── */

function fmtNum(n) {
  n = Number(n) || 0;
  if (n >= 1e9) return (n / 1e9).toFixed(1).replace('.0', '') + 'B';
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace('.0', '') + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace('.0', '') + 'K';
  return String(n);
}

function fmtBytes(b) {
  b = Number(b) || 0;
  if (b >= 1024 ** 3) return (b / 1024 ** 3).toFixed(1) + ' GB';
  if (b >= 1024 ** 2) return (b / 1024 ** 2).toFixed(0) + ' MB';
  if (b >= 1024) return (b / 1024).toFixed(0) + ' KB';
  return b + ' B';
}

function normalize(r) {
  return {
    id: String(r.id),
    keywords: typeof r.keywords === 'string' ? r.keywords : '',
    status: VALID_STATUS.has(r.status) ? r.status : 'new',
    views: Math.max(0, parseInt(r.views, 10) || 0),
    likes: Math.max(0, parseInt(r.likes, 10) || 0)
  };
}

function parseJsonl(text, target) {
  let bad = 0;
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    try {
      const obj = JSON.parse(line);
      if (!obj || !obj.id) { bad++; continue; }
      target.set(String(obj.id), normalize(obj));
    } catch (e) {
      bad++; // línea truncada por corte de luz: se ignora
    }
  }
  return bad;
}

/* ── red ────────────────────────────────────────────────── */

async function getText(url) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error(url + ' → HTTP ' + res.status);
  return res.text();
}

async function getJson(url) {
  return JSON.parse(await getText(url));
}

async function postJson(url, data) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });
  if (!res.ok) throw new Error(url + ' → HTTP ' + res.status);
  return res.json().catch(() => ({}));
}

async function putText(url, text, type) {
  const res = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': type || 'application/x-ndjson' },
    body: text
  });
  if (!res.ok) throw new Error(url + ' → HTTP ' + res.status);
  return res.json().catch(() => ({}));
}

/* ── avisos ─────────────────────────────────────────────── */

let toastTimer = null;
function toast(msg, isError) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.toggle('err', !!isError);
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 4200);
}

function banner(msg) {
  const el = $('banner');
  if (!msg) { el.classList.add('hidden'); return; }
  el.textContent = msg;
  el.classList.remove('hidden');
}

function overlay(on, text) {
  $('overlayText').textContent = text || 'Guardando…';
  $('overlay').classList.toggle('hidden', !on);
}

/* ── carga ──────────────────────────────────────────────── */

async function boot() {
  banner('');
  try {
    const [stateText, changesText, health] = await Promise.all([
      getText('/api/state'),
      getText('/api/changes'),
      getJson('/api/health').catch(() => null)
    ]);

    records = new Map();
    parseJsonl(stateText, records);

    const changes = new Map();
    parseJsonl(changesText, changes);
    changesCount = changes.size;

    // Los cambios son la última palabra.
    for (const [id, change] of changes) {
      const base = records.get(id);
      records.set(id, base ? Object.assign({}, base, change) : change);
    }

    buildKeywordFilter();
    render();
    updateHealth(health);
    banner('');
  } catch (err) {
    banner('No se pudo cargar el estado desde la Pico: ' + err.message +
      '. Comprueba que la placa está encendida y en la misma red.');
    $('countView').textContent = 'sin datos';
  }
}

function buildKeywordFilter() {
  const set = new Set();
  for (const r of records.values()) {
    for (const k of (r.keywords || '').split(',')) {
      const t = k.trim();
      if (t) set.add(t);
    }
  }
  const sel = $('kwFilter');
  const current = sel.value;
  sel.innerHTML = '<option value="">Todas las keywords</option>';
  for (const kw of Array.from(set).sort((a, b) => a.localeCompare(b))) {
    const opt = document.createElement('option');
    opt.value = kw;
    opt.textContent = kw;
    sel.appendChild(opt);
  }
  if (set.has(current)) sel.value = current;
}

function updateHealth(health) {
  if (!health) return;
  const free = health.free_bytes != null ? ' · SD ' + fmtBytes(health.free_bytes) + ' libres' : '';
  $('sdView').textContent = (health.videos != null ? health.videos + ' MP4' : 'SD') + free;
  $('changesView').textContent = changesCount + ' cambios sin compactar';
}

/* ── filtro y render ────────────────────────────────────── */

function filtered() {
  const kw = $('kwFilter').value;
  const onlyNew = $('btnSoloNuevo').classList.contains('on');
  const out = [];

  for (const r of records.values()) {
    if (onlyNew) {
      if (r.status !== 'new') continue;
    } else if (r.status === 'uploaded') {
      continue; // los subidos no se revisan
    }

    if (kw) {
      const kws = (r.keywords || '').split(',').map((s) => s.trim());
      if (!kws.includes(kw)) continue;
    }
    out.push(r);
  }

  out.sort((a, b) => (b.views - a.views) || a.id.localeCompare(b.id));
  return out;
}

function render() {
  const list = filtered().filter((r) => !actioned.has(r.id));
  const shown = list.slice(0, MAX_CARDS);
  const wanted = new Set(shown.map((r) => r.id));
  const grid = $('grid');

  // Destruir tarjetas que salen del top 3 (y con ellas su iframe).
  for (const [id, card] of Array.from(cards)) {
    if (!wanted.has(id)) {
      card.remove();
      cards.delete(id);
    }
  }

  // Crear solo las que faltan.
  for (const r of shown) {
    if (!cards.has(r.id)) cards.set(r.id, buildCard(r));
  }

  // Reordenar sin recrear iframes.
  shown.forEach((r, i) => {
    const card = cards.get(r.id);
    const ref = grid.children[i] || null;
    if (card && card !== ref) grid.insertBefore(card, ref);
  });

  $('countView').textContent = shown.length + ' de ' + list.length +
    ' vídeos (' + records.size + ' en total)';
  $('empty').classList.toggle('hidden', list.length !== 0);
}

function buildCard(r) {
  const card = document.createElement('article');
  card.className = 'card';
  card.dataset.id = r.id;
  card.dataset.status = r.status;

  const embed = document.createElement('div');
  embed.className = 'embed';

  const badge = document.createElement('span');
  badge.className = 'badge ' + r.status;
  badge.textContent = STATUS_LABEL[r.status] || r.status;
  embed.appendChild(badge);

  const iframe = document.createElement('iframe');
  iframe.loading = 'lazy';
  iframe.allow = 'autoplay; clipboard-write; encrypted-media; picture-in-picture; fullscreen';
  iframe.allowFullscreen = true;
  iframe.title = 'TikTok ' + r.id;
  iframe.src = 'https://www.tiktok.com/embed/v2/' + encodeURIComponent(r.id);
  embed.appendChild(iframe);

  const metrics = document.createElement('div');
  metrics.className = 'metrics';
  metrics.innerHTML =
    '<div class="metric views"><b>' + fmtNum(r.views) + '</b><span>views</span></div>' +
    '<div class="metric likes"><b>' + fmtNum(r.likes) + '</b><span>likes</span></div>';

  const actions = document.createElement('div');
  actions.className = 'actions';
  actions.innerHTML =
    '<button class="up" data-act="approved">Subir</button>' +
    '<button class="down" data-act="rejected">Descartar</button>' +
    '<button class="hold" data-act="pending">Pendiente</button>';

  card.appendChild(embed);
  card.appendChild(metrics);
  card.appendChild(actions);
  return card;
}

function actionCard(id, status, btn) {
  const rec = records.get(id);
  if (!rec || !VALID_STATUS.has(status)) return;

  btn.disabled = true;
  const updated = {
    id: rec.id,
    keywords: rec.keywords,
    status: status,
    views: rec.views,
    likes: rec.likes
  };

  postJson('/api/changes', updated)
    .then(() => {
      records.set(id, updated);
      actioned.add(id);
      changesCount++;
      $('changesView').textContent = changesCount + ' cambios sin compactar';
      render(); // entra el siguiente vídeo y se destruye este iframe
    })
    .catch((err) => {
      btn.disabled = false;
      toast('No se pudo guardar el cambio: ' + err.message, true);
    });
}

/* ── acciones de cabecera ───────────────────────────────── */

function dumpState() {
  const rows = Array.from(records.values())
    .sort((a, b) => a.id.localeCompare(b.id))
    .map((r) => JSON.stringify({
      id: r.id,
      keywords: r.keywords,
      status: r.status,
      views: r.views,
      likes: r.likes
    }));
  return rows.join('\n') + (rows.length ? '\n' : '');
}

async function saveAll() {
  if (saving) return;
  saving = true;
  overlay(true, 'Guardando ' + records.size + ' registros…');
  try {
    await putText('/api/state', dumpState());
    const res = await postJson('/api/compact', {});
    changesCount = 0;
    $('changesView').textContent = '0 cambios sin compactar';
    const health = await getJson('/api/health').catch(() => null);
    updateHealth(health);
    toast('Guardado: ' + (res.records != null ? res.records : records.size) + ' registros en la SD');
  } catch (err) {
    toast('Error al guardar: ' + err.message, true);
  } finally {
    saving = false;
    overlay(false);
  }
}

function openJson() {
  const rows = Array.from(records.values()).sort((a, b) => a.id.localeCompare(b.id));
  const text = JSON.stringify(rows, null, 2);
  const blob = new Blob([text], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const win = window.open(url, '_blank');

  if (!win) {
    const a = document.createElement('a');
    a.href = url;
    a.download = 'state.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast('Ventana bloqueada: se ha descargado state.json');
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

/* ── eventos ────────────────────────────────────────────── */

$('grid').addEventListener('click', (ev) => {
  const btn = ev.target.closest('button[data-act]');
  if (!btn) return;
  const card = btn.closest('.card');
  if (!card) return;
  actionCard(card.dataset.id, btn.dataset.act, btn);
});

$('kwFilter').addEventListener('change', render);

$('btnSoloNuevo').addEventListener('click', () => {
  const btn = $('btnSoloNuevo');
  const on = !btn.classList.contains('on');
  btn.classList.toggle('on', on);
  btn.setAttribute('aria-pressed', String(on));
  render();
});

$('btnJson').addEventListener('click', openJson);
$('btnSave').addEventListener('click', saveAll);

window.addEventListener('beforeunload', (ev) => {
  if (changesCount > 0) {
    ev.preventDefault();
    ev.returnValue = '';
  }
});

boot();
