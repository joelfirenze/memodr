// Memodr web app: vanilla JS, no build step. One brain, many doors; this is the browser door.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $('#view');
const state = { view: 'today', params: new URLSearchParams(), today: null, thread: [], seen: new Map(), cursor: null, listMode: 'timeline' };

// ── text helpers ───────────────────────────────────────────────────────────
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const trim = (s, n) => { s = String(s ?? '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
function rich(text) {
  let t = esc(text);
  t = t.replace(/https?:\/\/[^\s<]+/g, (u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u.length > 48 ? u.slice(0, 46) + '…' : u}</a>`);
  t = t.replace(/(^|[\s(])#([A-Za-z][\w-]*)/g, (m, pre, tag) => `${pre}<span class="tag" data-act="tag" data-tag="#${tag.toLowerCase()}">#${tag}</span>`);
  t = t.replace(/(^|[\s(])@([A-Za-z][\w-]*)/g, (m, pre, p) => `${pre}<span class="person" data-act="tag" data-tag="@${p.toLowerCase()}">@${p}</span>`);
  return t;
}
const pct = (p) => `${Math.round(p * 100)}%`;
// imported writing (kind 'article'), books ('book') and played podcast episodes ('episode') arrive as title + opening lines
const label = (e) => (e.title ? `${e.title}: ${e.text}` : e.text);
const headline = (e) => (e.title ? `<b class="etitle">${esc(e.title)}</b>` : '');
const safeUrl = (u) => (/^(https?:\/\/|\/library\/)/.test(u || '') ? u : '');  // the web, or an original saved in library/

// Markdown for reading imported articles: escaped first, then a small, known set of forms.
function mdInline(s) {
  const keep = [];
  const hold = (html) => { keep.push(html); return `\u0000${keep.length - 1}\u0000`; };
  let t = esc(s);
  t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (m, txt, u) => hold(`<a href="${u}" target="_blank" rel="noopener noreferrer">${txt}</a>`));
  t = t.replace(/https?:\/\/[^\s<\u0000]+/g, (u) => hold(`<a href="${u}" target="_blank" rel="noopener noreferrer">${u.length > 48 ? u.slice(0, 46) + '…' : u}</a>`));
  t = t.replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?![*\w])/g, '$1<em>$2</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  return t.replace(/\u0000(\d+)\u0000/g, (m, i) => keep[Number(i)]);
}
function md(text) {
  const blocks = String(text ?? '').split(/\n{2,}/);
  const out = [];
  for (let i = 0; i < blocks.length; i++) {
    const b = blocks[i];
    if (b.startsWith('```')) {
      let code = b;
      while (!/```\s*$/.test(code.slice(3)) && i + 1 < blocks.length) code += '\n\n' + blocks[++i];
      out.push(`<pre>${esc(code.replace(/^```\n?/, '').replace(/\n?```\s*$/, ''))}</pre>`);
      continue;
    }
    const img = b.match(/^!\[([^\]]*)\]\((https:\/\/[^)\s]+)\)\s*(?:\n\*([\s\S]*)\*)?$/);
    if (img) {
      out.push(`<figure><img src="${esc(img[2])}" alt="${esc(img[1])}" loading="lazy" referrerpolicy="no-referrer">${img[3] ? `<figcaption>${mdInline(img[3])}</figcaption>` : ''}</figure>`);
      continue;
    }
    const h = b.match(/^(#{2,4}) (.*)$/s);
    if (h) { const n = h[1].length + 1; out.push(`<h${n}>${mdInline(h[2])}</h${n}>`); continue; }
    if (b.startsWith('> ')) { out.push(`<blockquote>${mdInline(b.replace(/^> ?/gm, '')).replace(/\n/g, '<br>')}</blockquote>`); continue; }
    const lines = b.split('\n');
    if (lines.every((l) => l.startsWith('- '))) { out.push(`<ul>${lines.map((l) => `<li>${mdInline(l.slice(2))}</li>`).join('')}</ul>`); continue; }
    if (lines.every((l) => /^\d+\. /.test(l))) { out.push(`<ol>${lines.map((l) => `<li>${mdInline(l.replace(/^\d+\. /, ''))}</li>`).join('')}</ol>`); continue; }
    out.push(`<p>${mdInline(b).replace(/\n/g, '<br>')}</p>`);
  }
  return out.join('');
}

// dates: 'YYYY-MM-DDTHH:MM:SS' (no zone) parses as local time; date-only strings need building by hand
const day = (s) => { const [y, m, d] = s.slice(0, 10).split('-').map(Number); return new Date(y, m - 1, d); };
const todayStr = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const fmtTime = (iso) => iso.slice(11, 16);
function fmtDay(s, { long = false } = {}) {
  const d = day(s), now = new Date();
  const diff = Math.round((day(todayStr()) - d) / 864e5);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Yesterday';
  const opts = { weekday: long ? 'long' : 'short', day: 'numeric', month: long ? 'long' : 'short' };
  if (d.getFullYear() !== now.getFullYear()) opts.year = 'numeric';
  return d.toLocaleDateString(undefined, opts);
}
const fmtLong = (iso) => new Date(iso).toLocaleString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });

// ── API (with pairing key + offline queue) ─────────────────────────────────
const KEY = 'memodr.key', QUEUE = 'memodr.queue';
// Memodr was called Janus: carry over a pairing key and offline queue saved under the old names.
for (const [was, now] of [['janus.key', KEY], ['janus.queue', QUEUE]]) {
  const v = localStorage.getItem(was);
  if (v !== null && localStorage.getItem(now) === null) localStorage.setItem(now, v);
  if (v !== null) localStorage.removeItem(was);
}
async function api(path, { body } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  const k = localStorage.getItem(KEY);
  if (k) headers['X-Memodr-Key'] = k;
  let res;
  try {
    res = await fetch(path, { method: body ? 'POST' : 'GET', headers, body: body ? JSON.stringify(body) : undefined });
  } catch {  // still a TypeError, so captures made offline queue up as before
    setDown(true);
    throw new TypeError(onThisComputer() ? "Memodr has stopped. Open Start Memodr again" : "can't reach Memodr on your computer");
  }
  setDown(res.headers.get('X-Memodr-Offline') === '1');  // the service worker's last-seen copy: Memodr isn't answering
  if (res.status === 401) { showPair(); throw new Error('unpaired'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
// Memodr stopped (its window closed) or out of reach: say so plainly, and how to fix it.
const onThisComputer = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
function setDown(down) {
  const el = $('#down');
  if (!el || el.hidden === !down) return;
  el.hidden = !down;
  el.innerHTML = !down ? '' : onThisComputer()
    ? `<b>Memodr has stopped.</b> Its window was closed, or the computer restarted. Open <b>Start Memodr</b> in your Memodr folder to carry on.
       Anything you write meanwhile is kept in this browser and saved when Memodr is back. <button class="btn small" data-act="retry">Try again</button>`
    : `<b>Can't reach Memodr.</b> Check that your computer is on, Memodr's window is open there, and this phone is on the same Wi-Fi.
       Anything you write meanwhile is kept on this device and saved when Memodr is back. <button class="btn small" data-act="retry">Try again</button>`;
  if (!down && queue().length) flushQueue();
}
async function checkBack() {  // when you come back to the page: is Memodr there, and did files land in the Inbox?
  try {
    await api('/api/health');
  } catch { return; }
  if (state.view === 'today' && $('#inbox')) renderInbox(await api('/api/inbox').catch(() => null));
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkBack(); });
window.addEventListener('focus', () => checkBack());
const localISO = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 6e4).toISOString().slice(0, 19);
const deviceSource = () => (matchMedia('(pointer: coarse)').matches && innerWidth < 900 ? 'phone' : 'web');
const queue = () => JSON.parse(localStorage.getItem(QUEUE) || '[]');
function setQueue(q) {
  localStorage.setItem(QUEUE, JSON.stringify(q));
  const el = $('#sync');
  el.hidden = !q.length;
  el.textContent = `${q.length} waiting to sync`;
}
async function capture(text, extra = {}) {
  const body = { text, source: deviceSource(), ...extra };
  try {
    const res = await api('/api/capture', { body });
    if (!$('#history').hidden) loadHistory().catch(() => {});
    return res;
  } catch (e) {
    if (e.message === 'unpaired') throw e;
    if (e instanceof TypeError || !navigator.onLine) { // network down: keep it, sync later
      setQueue([...queue(), { ...body, created_at: localISO(Date.now()) }]);
      return { queued: true };
    }
    throw e;
  }
}
async function flushQueue() {
  let q = queue();
  for (const item of [...q]) {
    try { await api('/api/capture', { body: item }); q = q.slice(1); setQueue(q); } catch { break; }
  }
  if (!q.length && $('#sync').dataset.was) toast('Offline captures synced');
}

// ── UI primitives ──────────────────────────────────────────────────────────
let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 3200);
}
function removeCard(card) {
  if (!card) return;
  card.classList.add('leaving');
  setTimeout(() => {
    const face = card.closest('.face, .rows');
    card.remove();
    if (face && face.classList.contains('face') && !$('.card', face)) {
      face.insertAdjacentHTML('beforeend', `<p class="empty">${face.classList.contains('ahead') ? 'All clear ahead.' : 'Nothing else from the past today.'}</p>`);
    }
  }, 280);
}
function remember(entries) { for (const e of entries || []) state.seen.set(e.id, e); }

// ── composer ───────────────────────────────────────────────────────────────
const SYNTAX = [
  { label: 'todo … by fri', insert: 'todo: ', title: 'An open loop. Add a date: today, tomorrow, by friday, on 20 dec, in 2 weeks' },
  { label: 'predict … 70% by jun', insert: 'predict: ', title: 'A forecast you will grade later. Include a % and a date' },
  { label: 'future me in 6 months:', insert: 'future me in 6 months: ', title: 'A sealed letter that opens on that date' },
  { label: 'decided:', insert: 'decided: ', title: 'A decision. Memodr brings it back in 90 days for review' },
  { label: '#tag', insert: '#', title: 'Topic' },
  { label: '@person', insert: '@', title: 'Someone in your life' },
];
const PLACEHOLDERS = [
  "What's on your mind?",
  'What happened today that you want to remember?',
  'Anything you promised someone?',
  "What do you think will happen? (predict: … 70% by june)",
  'Write to yourself in six months…',
];

function mountComposer(el, { ref = null, prefill = '', autofocus = false, inSheet = false, onSaved } = {}) {
  el.innerHTML = `
    <form class="composer">
      <textarea rows="2" aria-label="Capture a thought" placeholder="${esc(ref ? 'What do you think about this now?' : PLACEHOLDERS[Math.floor(Math.random() * PLACEHOLDERS.length)])}"></textarea>
      <div class="composer-row">
        <div class="chips">${ref ? '' : SYNTAX.map((s) => `<button type="button" class="chip" data-insert="${esc(s.insert)}" title="${esc(s.title)}">${esc(s.label)}</button>`).join('')}</div>
        <span class="hint">⌘↵</span>
        <button class="btn primary" type="submit">Save</button>
      </div>
    </form>
    <div class="noticed-slot"></div>`;
  const form = $('form', el), ta = $('textarea', el), slot = $('.noticed-slot', el);
  ta.value = prefill;
  const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, innerHeight * 0.4) + 'px'; };
  ta.addEventListener('input', grow);
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) form.requestSubmit(); });
  $$('.chip', el).forEach((chip) => chip.addEventListener('click', () => {
    const ins = chip.dataset.insert;
    if (ins.endsWith(' ') && !ins.startsWith('#') && !ins.startsWith('@')) {
      ta.value = ins + ta.value.replace(/^(todo:|predict:|future me in 6 months:|decided:)\s*/i, '');
      ta.setSelectionRange(ta.value.length, ta.value.length);
    } else {
      const p = ta.selectionStart ?? ta.value.length;
      const pre = ta.value.slice(0, p), post = ta.value.slice(p);
      const glue = pre && !/\s$/.test(pre) ? ' ' : '';
      ta.value = pre + glue + ins + post;
      const at = (pre + glue + ins).length;
      ta.setSelectionRange(at, at);
    }
    ta.focus(); grow();
  }));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = ta.value.trim();
    if (!text) { ta.focus(); return; }
    const btn = $('button[type=submit]', form);
    btn.disabled = true;
    try {
      const res = await capture(text, ref ? { ref_id: ref, kind: 'reflection' } : {});
      ta.value = ''; grow();
      if (res.entry) remember([res.entry, ...(res.connections || [])]);
      slot.innerHTML = noticedHTML(res, inSheet);
      onSaved?.(res);
    } catch (err) {
      if (err.message !== 'unpaired') toast(`Couldn't save: ${err.message}`);
    } finally { btn.disabled = false; }
  });
  grow();
  if (autofocus) setTimeout(() => { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }, 60);
}

function noticedHTML(res, inSheet) {
  if (res.queued) return `<div class="noticed"><h4>Kept on this device for now</h4><ul><li>${onThisComputer()
    ? 'Memodr has stopped, so this is waiting in your browser. Open <b>Start Memodr</b> and it goes into your brain.'
    : "Memodr isn't reachable, so this is waiting on this device. It goes into your brain when Memodr is back."}</li></ul></div>`;
  const items = (res.noticed || []).map((n) => `<li>• ${esc(n)}</li>`);
  const conns = (res.connections || []).map((c) => `<li class="conn" data-act="entry" data-id="${c.id}"><span class="muted">↺ ${esc(c.ago)}</span> <span class="serif">${esc(trim(label(c), 96))}</span></li>`);
  if (!items.length && !conns.length) items.push('<li>Saved. Nothing to schedule; it will come back when it matters.</li>');
  if (res.enriching) items.push('<li class="muted">Claude is reading it for anything implicit…</li>');
  return `<div class="noticed"><h4>Memodr noticed</h4><ul>${items.join('')}${conns.length ? `<li class="muted" style="margin-top:6px">Connects to what you wrote before:</li>${conns.join('')}` : ''}</ul>
    ${inSheet ? '<div class="actions"><button class="btn small" data-act="close">Done</button></div>' : ''}</div>`;
}

// ── overlays: sheet, drawer, pairing ───────────────────────────────────────
function openSheet({ ref = null, prefill = '', prompt = '' } = {}) {
  closeOverlays();
  $('#scrim').hidden = false;
  $('#sheet').hidden = false;
  const r = ref ? state.seen.get(Number(ref)) : null;
  $('#sheet-title').textContent = prompt ? 'Pull the thread' : ref ? 'Reflect' : 'Capture';
  $('#sheet-ref').innerHTML = prompt ? `<blockquote class="ref-quote"><small>A thread to pull:</small>${esc(prompt)}</blockquote>`
    : r ? `<blockquote class="ref-quote"><small>${r.kind === 'episode' ? 'You played' : r.kind === 'book' ? 'You were reading' : r.kind === 'chat' ? 'You talked it through with Claude' : r.kind === 'clipping' ? 'You saved' : 'You wrote'}, ${esc(r.ago)}:</small>${esc(trim(label(r), 220))}</blockquote>` : '';
  mountComposer($('#sheet-composer'), {
    ref: ref ? Number(ref) : null, prefill, autofocus: true, inSheet: true,
    onSaved: (res) => { if (state.view === 'today' && !res.queued) refreshFaces().catch(() => {}); },
  });
}
function closeOverlays() {
  $('#scrim').hidden = true;
  $('#sheet').hidden = true;
  $('#drawer').hidden = true;
  $('#tooltip').hidden = true;
}
function showPair() { $('#pair').hidden = false; setTimeout(() => $('#pair-key').focus(), 50); }
$('#pair-form').addEventListener('submit', (e) => {
  e.preventDefault();
  localStorage.setItem(KEY, $('#pair-key').value.trim());
  $('#pair').hidden = true;
  route();
});
$('#scrim').addEventListener('click', closeOverlays);

async function openEntry(id) {
  const e = await api(`/api/entries/${id}`);
  remember([e, ...(e.connections || []), ...(e.reflections || [])]);
  const d = $('#drawer');
  $('#scrim').hidden = false;
  d.hidden = false;
  d.innerHTML = `
    <button class="btn ghost close" data-act="close" aria-label="Close">✕</button>
    <div class="eyebrow">${esc(fmtLong(e.created_at))}</div>
    <div class="muted" style="font-size:13px;margin-top:4px">${esc(e.ago)} · via ${esc(e.source)}${e.kind !== 'note' ? ` · ${esc(e.kind)}` : ''}</div>
    ${e.parent ? `<h4>In reply to</h4>${mini(e.parent)}` : ''}
    ${e.title ? `<h2 class="art-title">${esc(e.title)}</h2>
      <div class="muted art-by">${[e.meta?.author, e.meta?.publication || e.meta?.publisher].filter(Boolean).map(esc).join(' · ')}${safeUrl(e.meta?.url) ? ` · <a href="${esc(e.meta.url)}" target="_blank" rel="noopener noreferrer">${e.kind === 'book' ? `Open in ${esc(e.meta.store || 'the store')}` : e.kind === 'episode' ? 'Open the episode' : /^\/library\/.*\.pdf$/i.test(e.meta.url) ? 'Open the PDF' : e.kind === 'report' ? 'Read the original report' : e.kind === 'chat' ? 'Open it' : 'Read the original'} ↗</a>` : ''}</div>
      ${typeof e.meta?.share_read === 'number' ? `<div class="readbar" title="${esc(e.meta.reached || '')}"><span style="width:${Math.max(2, Math.round(e.meta.share_read * 100))}%"></span></div>` : ''}
      <div class="article">${md(e.body ?? e.text)}</div>
      ${e.meta?.path ? `<p class="muted art-path">Saved copy: <code>${esc(e.meta.path)}</code></p>` : ''}`
    : `<div class="full">${rich(e.text)}</div>`}
    ${e.comes_back ? `<p class="comes-back">↻ Comes back ${esc(e.comes_back.in)}, on ${esc(e.comes_back.label)} <button class="link" data-act="unschedule" data-id="${e.id}">Cancel</button></p>` : ''}
    ${e.meta?.question ? `<p class="muted serif">Answer to: “${esc(e.meta.question)}”</p>` : ''}
    ${e.meta?.summary ? `<p class="muted">${esc(e.meta.summary_by || 'Claude')}'s summary: ${esc(e.meta.summary)}</p>` : ''}
    <div class="actions">
      ${e.sealed ? '' : `<button class="btn" data-act="reflect" data-id="${e.id}">↳ Reflect on this</button>`}
      ${e.editable ? `<button class="btn" data-act="edit" data-id="${e.id}">✎ Edit</button>` : ''}
      ${e.sealed ? '' : `<button class="btn" data-act="schedule" data-id="${e.id}">${e.comes_back ? '↻ Change the date' : '↻ Bring it back on…'}</button>`}
      <button class="btn" data-act="star" data-id="${e.id}" data-on="${e.starred ? 1 : 0}">${e.starred ? '★ Resurfacing' : '☆ Resurface later'}</button>
    </div>
    <div class="drawer-slot"></div>
    ${e.loops.length ? `<h4>Open loops</h4><div class="rows">${e.loops.map((l) => loopRow(l, { compact: true })).join('')}</div>` : ''}
    ${e.predictions.length ? `<h4>Predictions</h4><div class="rows">${e.predictions.map((p) => predRow(p)).join('')}</div>` : ''}
    ${e.capsules.filter((c) => c.is_review).map((c) => `<h4>Decision review</h4><div class="row"><div class="main"><div class="t">${c.opened_at ? 'Reviewed' : `Comes back ${esc(c.opens_label)}`}</div><div class="s">${esc(c.opens_in || '')}</div></div></div>`).join('')}
    ${e.reflections?.length ? `<h4>Your later thoughts</h4>${e.reflections.map(mini).join('')}` : ''}
    <h4>Related across time</h4>
    ${e.connections?.length ? e.connections.map(mini).join('') : '<p class="empty">Nothing related yet. It will find its echoes.</p>'}`;
  d.scrollTop = 0;
}
const when = (e) => { const d = fmtDay(e.day); return ['Today', 'Yesterday'].includes(d) ? e.ago : `${e.ago} · ${d}`; };
const mini = (e) => `<div class="mini" data-act="entry" data-id="${e.id}"><div class="w">${esc(when(e))}</div><div class="t">${e.title ? `${headline(e)} · ${rich(trim(e.text, 140))}` : rich(trim(e.text, 220))}</div></div>`;

// ── shared row renderers ───────────────────────────────────────────────────
function loopRow(l, { compact = false } = {}) {
  const closed = l.status !== 'open';
  const flag = l.overdue ? `<span class="flag critical">⚠ Overdue</span> · ` : '';
  return `<div class="row ${closed ? 'closed' : ''}" data-card="loop-${l.id}">
    <div class="main"><div class="t">${rich(l.text)}</div>
      <div class="s">${flag}${esc(closed ? `${l.status} ${l.closed_at ? fmtDay(l.closed_at) : ''}` : l.snooze_label ? `snoozed ${l.snooze_label}` : l.due_label || `no date · opened ${l.age || ''}`)}${l.origin === 'claude' ? ' · found by Claude' : l.origin === 'ai' ? ' · found by AI' : ''}</div></div>
    <div class="actions">${closed
      ? `<button class="btn small ghost" data-act="loop" data-id="${l.id}" data-action="reopen">Reopen</button>`
      : `<button class="btn small good" data-act="loop" data-id="${l.id}" data-action="done">✓ Done</button>
         ${compact ? '' : `<button class="btn small" data-act="loop" data-id="${l.id}" data-action="snooze" data-days="1">Tomorrow</button>
         <button class="btn small" data-act="loop" data-id="${l.id}" data-action="snooze" data-days="7">Next week</button>`}
         <button class="btn small ghost" data-act="loop" data-id="${l.id}" data-action="drop">Drop</button>`}</div></div>`;
}
function predRow(p) {
  const graded = p.outcome !== null && p.outcome !== undefined;
  const res = { 1: 'Happened', 0: "Didn't happen", '-1': 'Voided' }[p.outcome];
  return `<div class="row" data-card="pred-${p.id}">
    <div class="main"><div class="t">${rich(p.claim)}</div>
      <div class="prob"><span>${pct(p.probability)}</span><span class="bar"><i style="width:${p.probability * 100}%"></i></span>
      <span>${graded ? esc(res) : p.due ? 'grade it now' : `graded ${esc(p.countdown || '')} · ${esc(p.resolve_label)}`}</span></div></div>
    ${!graded && p.due ? gradeButtons(p.id) : ''}</div>`;
}
const gradeButtons = (id) => `<div class="actions">
  <button class="btn small good" data-act="grade" data-id="${id}" data-outcome="yes">✓ It happened</button>
  <button class="btn small" data-act="grade" data-id="${id}" data-outcome="no">✗ It didn't</button>
  <button class="btn small ghost" data-act="grade" data-id="${id}" data-outcome="void">Unclear</button></div>`;

// ── views ──────────────────────────────────────────────────────────────────
const views = { today: viewToday, past: viewPast, ahead: viewAhead, ask: viewAsk, insights: viewInsights, doors: viewDoors };

async function route() {
  const [name, query] = location.hash.replace(/^#\/?/, '').split('?');
  const v = views[name] ? name : 'today';
  state.view = v;
  state.params = new URLSearchParams(query || '');
  $$('[data-nav]').forEach((a) => a.classList.toggle('on', a.dataset.nav === v));
  closeOverlays();
  try {
    await views[v]();
  } catch (e) {
    if (e.message !== 'unpaired') view.innerHTML = `<div class="page-head"><h1>Can't reach your brain</h1><p class="lede">${onThisComputer()
      ? 'Memodr has stopped. Open <b>Start Memodr</b> in your Memodr folder (double-click it), then press Try again.'
      : 'Check that your computer is on, Memodr\'s window is open there, and you\'re on the same Wi-Fi.'}</p>
      <p class="muted">${esc(e.message)}</p><p><button class="btn" data-act="retry">Try again</button></p></div>`;
  }
  view.focus({ preventScroll: true });
  scrollTo(0, 0);
}

// Today: the two faces
async function viewToday() {
  const td = await api('/api/today');
  state.today = td;
  railFoot(td.stats);
  const ahead = td.ahead.length, behind = td.behind.length;
  view.innerHTML = `
    <div class="today-head"><div>
      <div class="eyebrow">${esc(td.greeting)}</div>
      <h1>${esc(td.date_label)}</h1>
      <div class="meta">${ahead} thing${ahead === 1 ? '' : 's'} ahead<span class="dot">·</span>${behind} from the past<span class="dot">·</span>active ${td.stats.active_days_14} of the last 14 days</div>
    </div></div>
    <div id="start"></div>
    <div id="today-composer"></div>
    <div id="inbox"></div>
    <div id="prompts"></div>
    <div id="deck"></div>
    <div id="toread"></div>
    <div id="listen"></div>
    <div id="faces"></div>
    <p class="the-end">That's everything for today.</p>`;
  mountComposer($('#today-composer'), { onSaved: (res) => { if (!res.queued) refreshFaces().catch(() => {}); } });
  renderFaces(td);
  renderListen(td.listen);
  renderPrompts(td);
  state.deck = td.deck; state.deckRest = false;
  renderDeck();
  renderPile(td.pile);
  renderStart(td.welcome);
  renderInbox(td.inbox);
}
async function refreshFaces() {
  const td = await api('/api/today');
  state.today = td;
  renderFaces(td);
  renderListen(td.listen);
  railFoot(td.stats);
}
function renderFaces(td) {
  for (const c of td.behind) remember(c.entries || (c.entry ? [c.entry] : []));
  $('#faces').innerHTML = `
    <div class="faces ${td.order === 'ahead_first' ? 'ahead-first' : 'behind-first'}">
      <section class="face back" aria-labelledby="face-back">
        <div class="face-head"><span class="glyph" aria-hidden="true">◐</span><h2 id="face-back">Looking back</h2><span class="count">${td.behind.length}</span></div>
        ${td.behind.map(behindCard).join('') || '<p class="empty">No echoes today. Write something, and in a year it will be here.</p>'}
      </section>
      <section class="face ahead" aria-labelledby="face-ahead">
        <div class="face-head"><span class="glyph" aria-hidden="true">◑</span><h2 id="face-ahead">Looking ahead</h2><span class="count">${td.ahead.length}</span></div>
        ${td.ahead.map(aheadCard).join('') || '<p class="empty">Nothing needs you today.</p>'}
        ${td.upcoming.length ? `<div class="card" style="animation-delay:.1s"><div class="kicker"><b>Coming up</b> · next 7 to 14 days</div>
          <ul class="upcoming">${td.upcoming.map((u) => `<li><span class="when">${esc(u.when)}</span><span class="what">${esc(u.text)}</span></li>`).join('')}</ul></div>` : ''}
      </section>
    </div>`;
}
// Something to write about: the day's question, nudges to look ahead and threads to pull, side by side.
// Swipe, scroll or use the arrows; it never moves by itself.
const NUDGE_KIND = { predict: 'A prediction', todo: 'A promise', letter: 'A letter to future you', decide: 'A decision' };
function promptSlides(td) {
  const nudges = (td.prompts || []).map(nudgeHTML), threads = (td.threads || []).map(threadHTML);
  const mixed = [];
  for (let i = 0; i < Math.max(nudges.length, threads.length); i++) mixed.push(...nudges.slice(i, i + 1), ...threads.slice(i, i + 1));
  return [questionHTML(td.question), ...mixed];
}
function nudgeHTML(p, i) {
  return `<section class="prompt nudge"><div class="eyebrow">Look ahead<span class="dot">·</span>${esc(NUDGE_KIND[p.kind] || '')}</div>
    <p class="q">${esc(p.text)}</p>
    <div class="actions"><button class="btn small" data-act="nudge-write" data-i="${i}">Write it</button></div></section>`;
}
function renderPrompts(td) {
  const el = $('#prompts'), slides = promptSlides(td), n = slides.length;
  el.innerHTML = `<section class="prompts" aria-roledescription="carousel" aria-label="Something to write about">
    <div class="prompts-head"><h2>Something to write about</h2><span class="count" aria-live="polite"></span>
      <button class="btn small" data-act="prompt-step" data-step="-1" aria-label="Previous prompt">←</button>
      <button class="btn small" data-act="prompt-step" data-step="1" aria-label="Next prompt">→</button></div>
    <div class="prompts-track" tabindex="0" role="group" aria-label="Prompts: use the arrow keys to move">
      ${slides.map((h, i) => `<div class="slide" role="group" aria-roledescription="slide" aria-label="${i + 1} of ${n}">${h}</div>`).join('')}
    </div></section>`;
  const track = $('.prompts-track', el);
  const at = state.promptDay === td.date ? Math.min(state.promptAt || 0, n - 1) : 0;  // come back to where you were
  state.promptDay = td.date;
  markPrompt(at);
  track.scrollLeft = slideLeft(track, at);
  let sliding = null;  // where the arrows are taking it: quick presses add up instead of waiting for the slide
  track.slideTo = (to, calm) => {
    sliding = to;
    markPrompt(to);
    track.scrollTo({ left: slideLeft(track, to), behavior: calm ? 'auto' : 'smooth' });
  };
  for (const ev of ['touchstart', 'wheel', 'pointerdown']) track.addEventListener(ev, () => { sliding = null; }, { passive: true });
  track.addEventListener('scroll', () => {
    if (sliding !== null) {
      if (Math.abs(slideLeft(track, sliding) - track.scrollLeft) < 2) sliding = null;
      return;
    }
    const off = [...track.children].map((_, i) => Math.abs(slideLeft(track, i) - track.scrollLeft));
    markPrompt(off.indexOf(Math.min(...off)));
  }, { passive: true });
  track.addEventListener('keydown', (e) => {
    if (e.target !== track || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    stepPrompt(e.key === 'ArrowRight' ? 1 : -1);
  });
  bindQuestion();
}
const slideLeft = (track, i) => track.children[i].offsetLeft - track.children[0].offsetLeft;
function markPrompt(i) {
  const slides = $$('.prompts .slide');
  state.promptAt = i;
  $('.prompts .count').textContent = `${i + 1} of ${slides.length}`;
  slides.forEach((s, k) => { s.classList.toggle('on', k === i); s.inert = k !== i; });  // Tab stays on the one you're looking at
}
function stepPrompt(step) {  // past the last one is the first again
  const track = $('.prompts-track'), n = track.children.length, to = (state.promptAt + step + n) % n;
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches || Math.abs(to - state.promptAt) > 1;
  track.slideTo(to, calm);
}
function writeNudge(i) {
  const p = state.today.prompts[i], text = p.before + p.after;
  let ta = $('#today-composer textarea');
  if (!ta) return;
  if (ta.value.trim() && ta.value !== state.starter) {  // something half written: leave it be, and write this one in the sheet
    openSheet({ prefill: text });
    ta = $('#sheet textarea');
    setTimeout(() => ta.setSelectionRange(p.before.length, p.before.length), 80);
    return;
  }
  ta.value = state.starter = text;
  ta.dispatchEvent(new Event('input'));
  ta.scrollIntoView({ block: 'center', behavior: 'smooth' });
  ta.focus({ preventScroll: true });
  ta.setSelectionRange(p.before.length, p.before.length);
}
// Did you listen? New episodes of the shows you follow, asked about until you answer
function epRow(e) {
  const title = safeUrl(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}</a>` : esc(e.title);
  return `<div class="ep" data-card="ep-${e.id}">
    <div class="ep-meta">${esc(e.context)}</div>
    <div class="ep-title">${title}</div>
    <div class="actions">
      <button class="btn small good" data-act="ep" data-id="${e.id}" data-action="played">✓ Played it</button>
      <button class="btn small" data-act="ep" data-id="${e.id}" data-action="later">Not yet</button>
      <button class="btn small ghost" data-act="ep" data-id="${e.id}" data-action="skip">Not for me</button></div></div>`;
}
function renderListen(w) {
  const el = $('#listen');
  if (!el) return;
  const items = w?.items || [];
  if (!items.length) { el.innerHTML = ''; return; }
  const rest = items.slice(3);
  el.innerHTML = `<section class="listen" aria-labelledby="listen-h">
    <div class="listen-head"><span class="glyph" aria-hidden="true">♪</span><h2 id="listen-h">Did you listen?</h2><span class="count">${items.length}</span></div>
    ${items.slice(0, 3).map(epRow).join('')}
    ${rest.length ? `<details class="more-eps"><summary>${rest.length} more waiting</summary>${rest.map(epRow).join('')}</details>` : ''}</section>`;
}
function dropEp(row) {
  if (!row) return;
  row.classList.add('leaving');
  setTimeout(() => {
    const sec = row.closest('.listen');
    row.remove();
    if (!sec) return;
    const more = $('.more-eps', sec);
    if (more && $$(':scope > .ep', sec).length < 3 && $('.ep', more)) more.before($('.ep', more));
    if (more) { const n = $$('.ep', more).length; if (n) $('summary', more).textContent = `${n} more waiting`; else more.remove(); }
    const left = $$('.ep', sec).length;
    $('.count', sec).textContent = left;
    if (!left) sec.insertAdjacentHTML('beforeend', '<p class="empty">All answered. New episodes will appear here.</p>');
  }, 280);
}

// A thread to pull: one of today's directions, from across what you've read, written and heard.
function threadHTML(t, i) {
  const text = t.text.replace(/“([^”]{90,})”/g, (_, quote) => `“${trim(quote, 80)}”`);  // in full once you think it through
  const links = (t.entries || []).map((e) => `<button class="link" data-act="entry" data-id="${e.id}">${esc(trim(e.title, 48))}</button>`).join('<span class="dot">·</span>');
  return `<section class="prompt pull">
    <div class="eyebrow">A thread to pull<span class="dot">·</span>${esc(t.label)}</div>
    <p class="q${text.length > 130 ? ' long' : ''}">${esc(text)}</p>
    ${links ? `<div class="pull-links">${links}</div>` : ''}
    <div class="actions">
      ${t.card_id ? `<button class="btn small" data-act="deck" data-id="${t.card_id}" data-action="reading">I'll start it</button>`
        : `<button class="btn small" data-act="pull-write" data-i="${i}">Think it through</button>`}
    </div></section>`;
}
// The reading deck: a card at a time about the books in your life.
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
function deckHead(st) {
  const s = st.streak;
  const pct = Math.round(st.progress * 100);
  return `<div class="deck-head"><span class="glyph" aria-hidden="true">❧</span><h2 id="deck-h">Reading deck</h2>
    <span class="level" title="${st.next_level ? `${st.to_next} points to ${esc(st.next_level)}` : 'The top of the shelf'}">${esc(st.level)}
      <span class="bar" aria-hidden="true"><i style="width:${pct}%"></i></span><span class="pts">${st.points}</span></span>
    ${s.current > 1 ? `<span class="streak" title="Best: ${s.best} days">${s.current} days in a row</span>` : ''}
    ${s.fairy ? `<span class="fairy" title="The Streak Fairy covers a missed day so your streak survives it. You earn one every five days in a row.">🧚${s.fairy > 1 ? ' ×' + s.fairy : ''}</span>` : ''}</div>`;
}
// A space for commentary, on a book or anything on the pile: kept in Memodr as a dated thought on it.
function commentForm(kind, id, placeholder, label) {
  return `<form class="comment-form" data-kind="${kind}" data-id="${id}">
    <textarea name="comment" rows="2" placeholder="${esc(placeholder)}" aria-label="${esc(label)}"></textarea>
    <div class="comment-foot"><span class="kept" aria-live="polite"></span><button class="btn small">Save comment</button></div></form>`;
}
const cardComment = (c) => commentForm('deck', c.id, 'Commentary (optional): what you remember of it, what it meant, why it’s on the shelf…', `Commentary on ${c.title}`);
function bookCard(c) {
  const head = `<div class="book-meta">${esc(c.context)}</div>
    <div class="book-title">${esc(c.title)}</div>${c.author ? `<div class="book-by">${esc(c.author)}</div>` : ''}
    <p class="book-q">${esc(c.question)}</p>`;
  const b = (action, text, cls = '', when = '') => `<button class="btn small ${cls}" data-act="deck" data-id="${c.id}" data-action="${action}"${when ? ` data-when="${esc(when)}"` : ''}>${text}</button>`;
  if (c.type === 'when') {
    return `<div class="book" data-card="deck-${c.id}">${head}
      <div class="eras">${c.eras.map((e) => `<button class="chip era" data-act="deck" data-id="${c.id}" data-action="read" data-when="${esc(e.when)}">${esc(e.label)}</button>`).join('')}
        <form class="year-form" data-id="${c.id}"><input name="year" inputmode="numeric" maxlength="7" placeholder="Year" aria-label="The year you read it"></form></div>
      <div class="actions">${b('reading', 'Reading it now')}${b('not_read', 'Not read it')}${b('back', 'I want to come back to it')}${b('later', 'Ask me another day', 'ghost')}</div>${cardComment(c)}</div>`;
  }
  if (c.type === 'finished') {
    return `<div class="book" data-card="deck-${c.id}">${head}
      <div class="actions">${b('finished', '✓ Finished it', 'good')}${b('dropped', "Didn't finish")}${b('reading', 'Still reading')}${b('back', 'I want to come back to it')}${b('later', 'Ask me another day', 'ghost')}</div>${cardComment(c)}</div>`;
  }
  if (c.type === 'checkin') {
    return `<div class="book" data-card="deck-${c.id}">${head}
      <div class="actions">${b('finished', '✓ Finished it!', 'good')}${b('still', 'Still going')}${b('back', 'Set it aside to come back to')}${b('dropped', 'Put it down')}</div>${cardComment(c)}</div>`;
  }
  return `<div class="book" data-card="deck-now"><p class="book-q now-q">${esc(c.question)}</p><div class="book-meta">${esc(c.context)}</div>
    <form class="now-form"><input name="title" placeholder="Title" aria-label="Title" autocomplete="off" required><input name="author" placeholder="Author (optional)" aria-label="Author" autocomplete="off"><button class="btn small primary">Add</button></form>
    <div class="actions"><button class="btn small ghost" data-act="deck-none">${c.reading?.length ? 'Same as before' : 'Nothing right now'}</button></div></div>`;
}
function revealHTML(r) {
  const rev = r.reveal;
  const badges = (r.new_badges || []).map((x) => `<div class="badge-new"><span class="creature">${x.creature}</span><div><b>New badge: ${esc(x.name)}</b><div class="muted">${esc(x.how)}</div></div></div>`).join('');
  const ph = r.commented ? 'Anything to add?'
    : r.ask_line ? 'What stuck? What would you say about it now? (+5)'
    : r.status === 'reading' ? 'First impressions, or why this book now…'
    : r.status === 'dropped' ? 'Why you put it down…'
    : r.status === 'not_read' ? 'Why it’s on your list, or isn’t…' : 'Anything you’d like to say about it?';
  const stuck = r.card_id ? commentForm('deck', r.card_id, ph, 'Commentary on the book') : '';
  return `<div class="reveal">
    ${r.points ? `<div class="pop" aria-label="${r.points} points">+${r.points}</div>` : ''}
    <p class="said">${esc(r.message)}</p>
    ${rev ? `<p class="muted">${esc(rev.text)} ${rev.next ? `<button class="link" data-act="entry" data-id="${rev.next_id}">${esc(rev.next)}</button>` : ''}</p>` : ''}
    ${badges}${stuck}
    <div class="actions"><button class="btn small primary" data-act="deck-next">Next card</button><button class="btn small ghost" data-act="deck-rest">That's enough for today</button></div></div>`;
}
function mapHTML(rows) {
  rows = rows.slice(-36);
  const max = Math.max(1, ...rows.map((r) => r.n));
  const cells = rows.map((r) => {
    const lvl = r.n ? Math.min(5, Math.ceil((r.n / max) * 5)) : 0;
    const tip = `${r.year}: ${r.n ? plural(r.n, 'book') : 'nothing yet'}${r.rough ? ` (${r.rough} roughly dated)` : ''}`;
    return `<i class="y l${lvl}" title="${tip}" aria-label="${tip}"></i>`;
  }).join('');
  return `<div class="rmap" style="grid-template-columns:repeat(${rows.length},minmax(0,1fr))" role="img" aria-label="Books per year, ${rows[0]?.year} to ${rows.at(-1)?.year}">${cells}</div>
    <div class="rmap-axis"><span>${rows[0]?.year ?? ''}</span><span>${rows.at(-1)?.year ?? ''}</span></div>`;
}
function renderDeck(res) {
  const el = $('#deck');
  const d = res?.deck || state.deck;
  if (!el || !d) return;
  state.deck = d;
  const st = d.stats, c = d.card;
  const earned = d.badges.filter((b) => b.earned);
  const body = res ? revealHTML(res)
    : state.deckRest ? `<p class="empty">That's the deck for today. Another card tomorrow.</p>`
    : c ? bookCard(c) : `<p class="empty">Every card is answered. Tell Memodr what you're reading next.</p>`;
  el.innerHTML = `<section class="deck" aria-labelledby="deck-h">${deckHead(st)}${body}
    ${d.reading.length ? `<div class="reading-now"><span class="muted">Reading now:</span> ${d.reading.slice(0, 3).map((r) => esc(trim(r.title, 46))).join('<span class="dot">·</span>')}</div>` : ''}
    <details class="deck-more"><summary>${plural(st.dated, 'book')} dated<span class="dot">·</span>${earned.length} of ${d.badges.length} badges<span class="dot">·</span>${st.waiting} cards left</summary>
      ${mapHTML(d.map)}
      <div class="badges">${d.badges.map((b) => `<div class="badge ${b.earned ? 'on' : ''}" title="${esc(b.name)}: ${esc(b.how)}"><span class="creature" aria-hidden="true">${b.creature}</span><span>${esc(b.earned ? b.name : '?')}</span></div>`).join('')}</div>
    </details></section>`;
  const yf = $('.year-form', el);
  if (yf) yf.addEventListener('submit', (e) => { e.preventDefault(); deckAnswer(yf.dataset.id, 'read', yf.year.value.trim(), yf); });
  const nf = $('.now-form', el);
  if (nf) nf.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { renderDeck(await api('/api/deck/now', { body: { title: nf.title.value.trim(), author: nf.author.value.trim() } })); }
    catch (err) { toast(err.message); }
  });
}
const typedComment = (el) => $('.comment-form textarea', el?.closest('.book, .pile-item') || document.createElement('div'))?.value.trim() || '';
async function deckAnswer(id, action, when, from) {
  if (action === 'read' && !when) return;
  try {
    renderDeck(await api(`/api/deck/${id}`, { body: { action, when, comment: typedComment(from) } }));
    if (action === 'back') renderPile(await api('/api/pile'));  // it's on the To read pile now
  } catch (err) { toast(err.message); }
}
function refreshDeckHead(d) {
  if (d) state.deck = d;
  const h = $('#deck .deck-head');
  if (h && state.deck) h.outerHTML = deckHead(state.deck.stats);
}
function celebrate(r) {
  for (const b of r.new_badges || []) toast(`New badge: ${b.creature} ${b.name}. ${b.how}`);
  if (r.deck) refreshDeckHead(r.deck);
}
document.addEventListener('submit', async (e) => {
  const f = e.target.closest?.('.comment-form');
  if (!f) return;
  e.preventDefault();
  const text = f.comment.value.trim();
  if (!text) { f.comment.focus(); return; }
  const btn = $('button', f);
  btn.disabled = true;
  try {
    const url = f.dataset.kind === 'pile' ? `/api/pile/${f.dataset.id}` : `/api/deck/${f.dataset.id}`;
    const r = await api(url, { body: { action: 'comment', comment: text } });
    f.comment.value = '';
    f.comment.placeholder = 'Anything to add?';
    $('.kept', f).textContent = `✓ Kept with it${r.points ? ` · +${r.points}` : ''}`;
    celebrate(r);
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; }
});
document.addEventListener('submit', async (e) => {
  const f = e.target.closest?.('.edit-form');
  if (!f) return;
  e.preventDefault();
  const text = $('textarea', f).value.trim();
  if (!text) return;
  try {
    const r = await api(`/api/entries/${f.dataset.id}/edit`, { body: { text } });
    const said = (r.noticed || []).join(' ');
    toast(said ? `Saved. ${said}` : 'Saved.');
    await openEntry(Number(f.dataset.id));
    refreshFaces().catch(() => {});
  } catch (err) { toast(err.message); }
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.closest?.('.comment-form, .edit-form')) e.target.closest('.comment-form, .edit-form').requestSubmit();
});

// To read: lists of things lined up (a course's readings, reports), each read or shelved.
function pileRow(it) {
  const title = it.entry_id ? `<button class="link" data-act="entry" data-id="${it.entry_id}">${esc(it.title)}</button>`
    : safeUrl(it.url) ? `<a href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">${esc(it.title)}</a>` : esc(it.title);
  const ext = it.entry_id && safeUrl(it.url) ? ` <a class="ext" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer" aria-label="Open the original">↗</a>` : '';
  const meta = [it.by, it.when].filter(Boolean).join(' · ');
  return `<div class="ep pile-item" data-card="pile-${it.id}">
    ${meta ? `<div class="ep-meta">${esc(meta)}</div>` : ''}
    <div class="ep-title">${title}${ext}</div>
    ${it.why ? `<div class="pile-why">${esc(it.why)}</div>` : ''}
    <div class="actions">
      <button class="btn small good" data-act="pile" data-id="${it.id}" data-action="read">✓ Read it</button>
      <button class="btn small" data-act="pile" data-id="${it.id}" data-action="shelve">Shelve it</button>
      <button class="btn small ghost" data-act="pile-comment" data-id="${it.id}">Comment</button></div></div>`;
}
// First run: where things are and how to start. Put away with "Got it".
function renderStart(w) {
  const el = $('#start');
  if (!el) return;
  if (!w) { el.innerHTML = ''; return; }
  el.innerHTML = `<section class="listen start" aria-labelledby="start-h">
    <div class="listen-head"><span class="glyph" aria-hidden="true">✦</span><h2 id="start-h">Welcome to Memodr</h2></div>
    <ol class="start-steps">
      <li><b>Write anything in the box below</b> and press Save. Memodr keeps it, and brings it back when it matters:
        a year from now, or on the day you said. Try <code>todo: call Sam by friday</code> or <code>future me in 6 months: how's the new job?</code></li>
      <li><b>Bring in what you've already written.</b> Put text, markdown${w.pdf_ok ? ' or PDF' : ''} files in your Inbox folder, then come back here and press <i>Bring them in</i>.
        Each one lands on the date it was written.
        Word, TextEdit and web-page files work too.
        <div class="start-path"><button class="btn small" data-act="inbox-open">Open the Inbox folder</button> <span class="muted">${esc(w.inbox)}</span></div></li>
      <li><b>Everything stays on this computer</b>, in one file: <span class="muted">${esc(w.brain_file)}</span>.
        Memodr keeps a copy of it every day, in the <i>backups</i> folder next to it.</li>
      <li><b>Leave Memodr's small window open</b> while you use it. Closing it stops Memodr. Next time, open <b>Start Memodr</b> again.</li>
      <li><b>On your phone too?</b> On the <a href="#/doors">Doors</a> page, press <i>Let my phone in</i>.</li>
    </ol>
    <p class="muted" style="font-size:13px;margin:8px 0 0">Put this away whenever you like. <i>Help</i>, at the bottom of the menu, brings it back.</p>
    <div class="actions"><button class="btn small primary" data-act="welcome-done">Got it</button></div></section>`;
}
// Files dropped in the Inbox folder, waiting to come in.
function renderInbox(w) {
  const el = $('#inbox');
  if (!el) return;
  if (!w || (!w.waiting && !w.cannot_n)) { el.innerHTML = ''; return; }
  const n = w.waiting, more = n - w.names.length;
  el.innerHTML = `<section class="listen inbox" aria-labelledby="inbox-h">
    <div class="listen-head"><span class="glyph" aria-hidden="true">⇩</span><h2 id="inbox-h">Inbox</h2><span class="count">${n}</span></div>
    ${n ? `<p class="inbox-names">${w.names.map(esc).join(' · ')}${more > 0 ? ` and ${more} more` : ''}</p>` : ''}
    ${w.cannot_n ? `<p class="muted inbox-cannot">${w.cannot_n} file${w.cannot_n === 1 ? '' : 's'} Memodr can't read (${w.cannot.map(esc).join(', ')}).
      It reads text, markdown, Word, RTF, OpenDocument and web-page files${w.pdf_ok ? ' and PDFs' : ', and PDFs once the free tool poppler is installed (see the README)'}.
      To bring one in, open it and save it as one of those: from Pages, <i>File → Export To → Word</i>. Pictures and videos stay where they are.</p>` : ''}
    <div class="actions">${n ? `<button class="btn small primary" data-act="inbox-in">Bring ${n === 1 ? 'it' : 'them'} in</button>` : ''}
      <button class="btn small" data-act="inbox-skip" title="Leave ${w.groups.length === 1 ? esc(w.groups[0]) : 'these'} alone. Nothing is moved or deleted.">Skip ${w.one_folder ? 'this folder' : n + w.cannot_n === 1 ? 'it' : 'them'}</button>
      <button class="btn small ghost" data-act="inbox-open">Open the folder</button></div></section>`;
}
function inboxSkipped(res) {
  const el = $('#inbox');
  if (!el) return;
  el.innerHTML = `<section class="listen inbox"><p class="inbox-names">${esc(res.message)}</p>
    <div class="actions"><button class="btn small ghost" data-act="inbox-unskip" data-names="${esc(JSON.stringify(res.skipped))}">Undo</button></div></section>`;
}
function renderPile(p) {
  const el = $('#toread');
  if (!el) return;
  if (!p?.lists?.length) { el.innerHTML = ''; return; }
  el.innerHTML = `<section class="listen toread" aria-labelledby="toread-h">
    <div class="listen-head"><span class="glyph" aria-hidden="true">❏</span><h2 id="toread-h">To read</h2><span class="count">${p.waiting}</span></div>
    ${p.lists.map((l) => `<div class="pile-list"><div class="pile-name">${esc(l.name)}<span class="n">${l.items.length}</span></div>
      ${pileRow(l.items[0])}
      ${l.items.length > 1 ? `<details class="more-eps"><summary>${l.items.length - 1} more in this list</summary>${l.items.slice(1).map(pileRow).join('')}</details>` : ''}</div>`).join('')}</section>`;
}
function dropPile(row) {
  if (!row) return;
  row.classList.add('leaving');
  setTimeout(() => {
    const list = row.closest('.pile-list'), sec = row.closest('.toread');
    row.remove();
    if (list) {
      const more = $('.more-eps', list);
      if (!$(':scope > .pile-item', list) && more && $('.pile-item', more)) more.before($('.pile-item', more));
      if (more) { const n = $$('.pile-item', more).length; if (n) $('summary', more).textContent = `${n} more in this list`; else more.remove(); }
      const left = $$('.pile-item', list).length;
      if (left) $('.pile-name .n', list).textContent = left; else list.remove();
    }
    if (sec) {
      const all = $$('.pile-item', sec).length;
      $('.count', sec).textContent = all;
      if (!all) sec.insertAdjacentHTML('beforeend', '<p class="empty">The pile is clear.</p>');
    }
  }, 280);
}

function questionHTML(q) {
  return `<section class="prompt question" id="question"><div class="eyebrow">Question of the day</div><p class="q">${esc(q.text)}</p>
    ${q.answered ? `<div class="answered">${esc(q.answer)}</div>`
      : `<form id="q-form"><input id="q-input" placeholder="A sentence is plenty…" aria-label="Your answer" autocomplete="off"><button class="btn primary">Answer</button></form>`}</section>`;
}
function bindQuestion() {
  const f = $('#q-form');
  if (!f) return;
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = $('#q-input').value.trim();
    if (!text) return;
    await api('/api/question', { body: { text, source: deviceSource() } });
    $('#question').outerHTML = questionHTML({ ...state.today.question, answered: true, answer: text });
    toast('Saved. Your answer becomes part of today’s page.');
  });
}

function aheadCard(c, i) {
  const delay = `style="animation-delay:${i * 0.04}s"`;
  if (c.type === 'capsule') {
    return `<article class="card envelope" data-card="cap-${c.id}" ${delay}>
      <div class="envelope-head"><div class="seal" aria-hidden="true">${c.scheduled ? '↻' : c.is_review ? '⚖' : '✉'}</div>
        <div><h3>${esc(c.title)}</h3><div class="muted" style="font-size:13px">${esc(c.context)}</div></div></div>
      <div class="letter-slot"></div>
      <div class="actions"><button class="btn primary" data-act="open-capsule" data-id="${c.id}" data-entry="${c.entry_id}">${c.scheduled ? 'Read it again' : c.is_review ? 'Review the decision' : 'Open the letter'}</button></div></article>`;
  }
  if (c.type === 'grade') {
    return `<article class="card" data-card="pred-${c.id}" ${delay}>
      <div class="kicker"><span class="flag due">◎ Time to grade</span> · ${esc(c.context)}</div>
      <div class="body">${rich(c.text)}</div>
      <div class="prob"><span>${pct(c.probability)}</span><span class="bar"><i style="width:${c.probability * 100}%"></i></span><span>your confidence</span></div>
      ${gradeButtons(c.id)}</article>`;
  }
  return `<article class="card ${c.overdue ? 'overdue' : ''}" data-card="loop-${c.id}" ${delay}>
    <div class="kicker">${c.overdue ? '<span class="flag critical">⚠ Overdue</span>' : '<span class="flag due">● Due today</span>'} · ${esc(c.context)}</div>
    <div class="body clickable" data-act="entry" data-id="${c.entry_id}">${rich(c.text)}</div>
    <div class="actions">
      <button class="btn small good" data-act="loop" data-id="${c.id}" data-action="done">✓ Done</button>
      <button class="btn small" data-act="loop" data-id="${c.id}" data-action="snooze" data-days="1">Tomorrow</button>
      <button class="btn small" data-act="loop" data-id="${c.id}" data-action="snooze" data-days="7">Next week</button>
      <button class="btn small ghost" data-act="loop" data-id="${c.id}" data-action="drop">Let it go</button></div></article>`;
}
function behindCard(c, i) {
  const delay = `style="animation-delay:${i * 0.04}s"`;
  if (c.type === 'echo') {
    return `<article class="card" data-card="echo-${i}" ${delay}>
      <div class="echo-head"><div class="echo-title">${esc(c.title)}</div><div class="when">${esc(c.context)}</div></div>
      ${c.entries.map((e) => `<div class="body clickable" data-act="entry" data-id="${e.id}">${headline(e)}${rich(e.text)}</div>`).join('')}
      <div class="actions"><button class="btn small" data-act="reflect" data-id="${c.entries[0].id}">↳ What do you think now?</button></div></article>`;
  }
  if (c.type === 'resurface' || c.type === 'gem') {
    return `<article class="card" data-card="rs-${c.id}" ${delay}>
      <div class="kicker"><b>${esc(c.title)}</b> · ${esc(c.context)}</div>
      <div class="body clickable" data-act="entry" data-id="${c.entry.id}">${headline(c.entry)}${rich(c.entry.text)}</div>
      <div class="actions">
        <button class="btn small" data-act="resurface" data-id="${c.id}" data-action="keep">↻ Keep bringing it back</button>
        <button class="btn small ghost" data-act="resurface" data-id="${c.id}" data-action="enough">That's enough</button>
        <button class="btn small ghost" data-act="reflect" data-id="${c.id}">↳ Reflect</button></div></article>`;
  }
  return `<article class="card" data-card="loop-${c.id}" ${delay}>
    <div class="kicker"><b>${esc(c.title)}</b> · ${esc(c.context)}</div>
    <div class="body clickable" data-act="entry" data-id="${c.entry_id}">${rich(c.text)}</div>
    <div class="actions">
      <button class="btn small" data-act="loop" data-id="${c.id}" data-action="touch">Yes, still matters</button>
      <button class="btn small good" data-act="loop" data-id="${c.id}" data-action="done">✓ Already done</button>
      <button class="btn small ghost" data-act="loop" data-id="${c.id}" data-action="drop">Let it go</button></div></article>`;
}

// Past: timeline, heatmap, search
async function viewPast() {
  const tag = state.params.get('tag'), dayP = state.params.get('day'), q = state.params.get('q') || '';
  const filter = tag ? tag : dayP ? fmtDay(dayP, { long: true }) : '';
  view.innerHTML = `
    <div class="page-head"><h1>Past</h1><p class="lede">Everything you've written, in time order. Nothing to file; everything findable.</p></div>
    <div class="heat-wrap" id="heat"><div class="muted">Loading your year…</div></div>
    <div class="toolbar">
      <input class="search" id="search" type="search" placeholder="Search your past: words, #tags, @people" value="${esc(q)}" aria-label="Search">
      ${filter ? `<span class="filter-pill">${esc(filter)}<button data-act="clear-filter" aria-label="Clear filter">×</button></span>` : ''}
    </div>
    <div id="list"></div><div class="load-more" id="more"></div>`;
  api('/api/activity').then((a) => drawHeatmap($('#heat'), a, dayP));
  const input = $('#search');
  let t;
  input.addEventListener('input', () => {
    clearTimeout(t);
    t = setTimeout(() => {
      const v = input.value.trim();
      history.replaceState(null, '', v ? `#/past?q=${encodeURIComponent(v)}` : '#/past');
      v ? runSearch(v) : loadTimeline(true);
    }, 280);
  });
  q ? runSearch(q) : loadTimeline(true);
}
async function loadTimeline(reset) {
  const tag = state.params.get('tag'), dayP = state.params.get('day');
  const p = new URLSearchParams({ limit: 60 });
  if (tag) p.set('tag', tag);
  if (dayP) {
    const next = day(dayP); next.setDate(next.getDate() + 1);
    p.set('start', dayP);
    p.set('end', `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`);
  }
  if (!reset && state.cursor) p.set('before', state.cursor);
  const res = await api(`/api/timeline?${p}`);
  remember(res.entries);
  state.cursor = res.next_before;
  const html = groupByDay(res.entries);
  if (reset) $('#list').innerHTML = html || '<p class="empty">Nothing here yet.</p>';
  else $('#list').insertAdjacentHTML('beforeend', html);
  $('#more').innerHTML = res.next_before ? '<button class="btn" data-act="more">Further back</button>' : res.entries.length ? '<p class="the-end" style="margin-top:10px">The beginning.</p>' : '';
}
async function runSearch(q) {
  const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
  remember(res.results);
  $('#more').innerHTML = '';
  $('#list').innerHTML = res.results.length
    ? `<p class="muted" style="margin:4px 0 0">${res.results.length} result${res.results.length === 1 ? '' : 's'}, best matches first</p><div class="entries" style="margin-top:10px">${res.results.map((e) => entryRow(e, true)).join('')}</div>`
    : '<p class="empty">Nothing matches. Try fewer words, or a #tag.</p>';
}
function groupByDay(entries) {
  const groups = [];
  for (const e of entries) {
    const g = groups[groups.length - 1];
    if (g && g.day === e.day) g.items.push(e); else groups.push({ day: e.day, items: [e] });
  }
  return groups.map((g) => `<section class="day-group"><h3>${esc(fmtDay(g.day, { long: true }))}<span class="echo-hint">${esc(g.items[0].ago === 'just now' ? '' : '')}</span></h3>
    <div class="entries">${g.items.map((e) => entryRow(e)).join('')}</div></section>`).join('');
}
function entryRow(e, withDate = false) {
  const badges = [];
  if (!['note', 'answer'].includes(e.kind)) badges.push(`<span class="badge">${esc(e.kind)}</span>`);
  if (e.kind === 'answer' && e.meta?.question) badges.push(`<span class="badge">answer: ${esc(trim(e.meta.question, 40))}</span>`);
  for (const l of e.loops) badges.push(`<span class="badge loop ${l.status !== 'open' ? 'done' : ''}">○ ${esc(trim(l.text, 32))}${l.status === 'open' && l.due_label ? ` · ${esc(l.due_label)}` : ''}</span>`);
  for (const p of e.predictions) badges.push(`<span class="badge pred">◎ ${pct(p.probability)}${p.outcome === 1 ? ' · ✓ happened' : p.outcome === 0 ? ' · ✗ didn’t' : ''}</span>`);
  if (e.ref_id) badges.push('<span class="badge">↳ reflection</span>');
  if (e.source !== 'web') badges.push(`<span class="badge src">via ${esc(e.source)}</span>`);
  return `<article class="entry" data-act="entry" data-id="${e.id}">
    <div class="time">${esc(fmtTime(e.created_at))}</div>
    <div><div class="text ${e.sealed ? 'sealed' : ''}">${headline(e)}${rich(e.text)}</div>
      ${withDate || badges.length ? `<div class="badges">${withDate ? `<span class="badge src">${esc(fmtDay(e.day))} · ${esc(e.ago)}</span>` : ''}${badges.join('')}</div>` : ''}</div>
    <button class="star ${e.starred ? 'on' : ''}" data-act="star" data-id="${e.id}" data-on="${e.starred ? 1 : 0}" aria-label="${e.starred ? 'Stop resurfacing' : 'Resurface this later'}" title="${e.starred ? 'Resurfacing' : 'Resurface this later'}">★</button></article>`;
}

function drawHeatmap(el, days, selected) {
  const step = 14, cell = 11, left = 30, top = 18;
  const first = day(days[0].date);
  const offset = (first.getDay() + 6) % 7; // Monday = 0
  const cols = Math.ceil((days.length + offset) / 7);
  const W = left + cols * step, H = top + 7 * step;
  const level = (n) => (n === 0 ? 0 : n === 1 ? 2 : n === 2 ? 3 : n === 3 ? 4 : 5);
  let cells = '', months = '';
  let lastMonth = -1;
  days.forEach((d, i) => {
    const idx = i + offset, col = Math.floor(idx / 7), row = idx % 7;
    const dt = day(d.date);
    if (row === 0 || i === 0) {
      if (dt.getMonth() !== lastMonth && col < cols - 1) {
        months += `<text x="${left + col * step}" y="11">${dt.toLocaleDateString(undefined, { month: 'short' })}</text>`;
        lastMonth = dt.getMonth();
      }
    }
    const tip = `<b>${esc(dt.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }))}</b><br>${d.count ? `${d.count} entr${d.count === 1 ? 'y' : 'ies'}` : 'Nothing written'}`;
    cells += `<rect class="cell ${d.date === selected ? 'sel' : ''}" x="${left + col * step}" y="${top + row * step}" width="${cell}" height="${cell}" rx="2.5" fill="var(--seq-${level(d.count)})" data-tip="${esc(tip)}" data-act="day" data-date="${d.date}" style="cursor:pointer"></rect>`;
  });
  const dayLabels = ['Mon', '', 'Wed', '', 'Fri', '', ''].map((l, r) => (l ? `<text x="0" y="${top + r * step + 9}">${l}</text>` : '')).join('');
  const total = days.reduce((s, d) => s + d.count, 0), active = days.filter((d) => d.count).length;
  el.innerHTML = `<div class="heat-head"><div><b>${total}</b> <span class="muted">${total === 1 ? 'entry' : 'entries'} on</span> <b>${active}</b> <span class="muted">${active === 1 ? 'day' : 'days'} this past year</span></div>
    <div class="legend" aria-hidden="true">Less ${[0, 2, 3, 4, 5].map((l) => `<span class="sw" style="background:var(--seq-${l})"></span>`).join('')} More</div></div>
    <div class="heat-scroll"><svg class="heat" viewBox="0 0 ${W} ${H}" style="min-width:${Math.round(W * 0.72)}px" role="img" aria-label="Writing activity over the past year: ${total} entries on ${active} days">${months}${dayLabels}${cells}</svg></div>`;
  const sc = $('.heat-scroll', el);
  sc.scrollLeft = sc.scrollWidth;
}

// Ahead: everything forward-looking
async function viewAhead() {
  const h = await api('/api/horizon');
  const L = h.loops;
  const openCount = Object.values(L).reduce((s, a) => s + a.length, 0);
  const due = h.predictions.filter((p) => p.due), pending = h.predictions.filter((p) => !p.due);
  const ready = h.capsules.filter((c) => c.ready);
  const sealed = h.capsules.filter((c) => c.sealed && !c.scheduled), back = h.capsules.filter((c) => c.sealed && c.scheduled);
  const groups = [['overdue', 'Overdue', 'critical'], ['today', 'Today'], ['week', 'This week'], ['later', 'Later'], ['someday', 'Someday · no date'], ['snoozed', 'Snoozed']];
  view.innerHTML = `
    <div class="page-head"><h1>Ahead</h1><p class="lede">Promises, forecasts and letters. Every one of them will eventually close and become part of your past.</p></div>
    ${ready.length || due.length ? `<div class="section"><h2>Ready now</h2>
      <div class="rows">${ready.map((c) => `<div class="row" data-card="cap-${c.id}"><div class="main"><div class="t">${c.scheduled ? '↻ Back, as you asked' : c.is_review ? '⚖ A decision to review' : '✉ A letter from past you'}</div><div class="s">written ${esc(c.written)}</div></div>
        <div class="actions"><button class="btn small primary" data-act="open-capsule" data-id="${c.id}" data-entry="${c.entry_id}">Open</button></div></div>`).join('')}
      ${due.map(predRow).join('')}</div></div>` : ''}
    <div class="section"><h2>Open loops <span class="count">${openCount}</span></h2>
      ${groups.filter(([k]) => L[k].length).map(([k, label, cls]) => `<div class="group-label ${cls || ''}">${cls ? '⚠ ' : ''}${label}</div><div class="rows">${L[k].map((l) => loopRow(l)).join('')}</div>`).join('') || '<p class="empty">No open loops. Remarkable.</p>'}
    </div>
    <div class="section"><h2>Predictions <span class="count">${pending.length} pending</span></h2>
      <div class="rows">${pending.map(predRow).join('') || '<p class="empty">No open predictions. Try “predict: … 60% by june”.</p>'}</div></div>
    ${back.length ? `<div class="section"><h2>Coming back <span class="count">${back.length}</span></h2>
      <p class="muted section-note">Entries you asked to see again on a date. Change the date or cancel it from the entry.</p>
      <div class="rows">${back.map((c) => `<div class="row" data-card="cap-${c.id}"><div class="main">
        <div class="t clickable" data-act="entry" data-id="${c.entry_id}">${rich(trim(c.text || '', 160))}</div>
        <div class="s">↻ comes back ${esc(c.opens_in)} · ${esc(c.opens_label)}</div></div></div>`).join('')}</div></div>` : ''}
    <div class="section"><h2>Sealed letters <span class="count">${sealed.length}</span></h2>
      ${sealed.length ? `<div class="capsule-grid">${sealed.map((c) => `<div class="sealed-card"><div class="eyebrow">${c.is_review ? '⚖ Decision review' : '✉ Sealed'}</div>
        <div class="big">opens ${esc(c.opens_in)}</div><div class="s">written ${esc(c.written)} · ${esc(c.opens_label)}</div></div>`).join('')}</div>`
        : '<p class="empty">No letters waiting. Try “future me in 3 months: …”.</p>'}</div>
    ${h.closed_recently.length ? `<div class="section"><h2>Closed this week <span class="count">${h.closed_recently.length}</span></h2><div class="rows">${h.closed_recently.map((l) => loopRow(l)).join('')}</div></div>` : ''}`;
}

// Ask: recall
async function viewAsk() {
  let sugg = ['What happened one year ago?', 'What was on my mind last month?', 'What did I decide this year?'];
  try {
    const ins = await api('/api/insights');
    const t = ins.themes[0]?.tag, p = ins.people[0]?.person;
    if (t) sugg.splice(1, 0, `What have I said about #${t}?`);
    sugg.unshift(`What do I have on ${t && !/^(inbox|medium|kindle|play-books|keep|star|books?|reading|reports?|articles?|podcasts?|episodes?|chats?|claude|own-work)$/.test(t) ? t.replace(/-/g, ' ') : 'systems thinking'}?`);
    if (p) sugg.push(`What's been going on with @${p}?`);
    if (ins.calibration.n) sugg.push('What have I predicted?');
  } catch { /* suggestions are optional */ }
  view.innerHTML = `
    <div class="page-head"><h1>Ask your past</h1><p class="lede">Questions about what you've lived and thought. Answers point back to what you actually wrote.
      Ask <i>What do I have on …?</i> to see everything on a topic, and narrow it down.</p></div>
    <form class="ask-form" id="ask-form"><input id="ask-input" placeholder="What was I worried about last month?" aria-label="Question" autocomplete="off"><button class="btn primary">Ask</button></form>
    <div class="chips">${sugg.map((s) => `<button class="chip" data-act="ask" data-q="${esc(s)}">${esc(s)}</button>`).join('')}</div>
    <div class="thread" id="thread"></div>`;
  $('#ask-form').addEventListener('submit', (e) => { e.preventDefault(); const q = $('#ask-input').value.trim(); if (q) { $('#ask-input').value = ''; runAsk(q); } });
  renderThread();
  const pending = state.params.get('q');
  if (pending) { history.replaceState(null, '', '#/ask'); runAsk(pending); }
  setTimeout(() => $('#ask-input')?.focus(), 50);
}
async function runAsk(q) {
  if (state.view !== 'ask') { location.hash = `#/ask?q=${encodeURIComponent(q)}`; return; }
  const item = { q, pending: true };
  state.thread.unshift(item);
  renderThread();
  try {
    Object.assign(item, await api('/api/ask', { body: { q } }), { pending: false });
    remember(item.sources);
  } catch (e) {
    Object.assign(item, { pending: false, answer: `Couldn't ask: ${e.message}`, sources: [], mode: 'error' });
  }
  renderThread();
}
function renderThread() {
  const el = $('#thread');
  if (!el) return;
  el.innerHTML = state.thread.map((t, i) => `<div class="qa"><div class="q">${esc(t.q)}</div>
    ${t.pending ? '<div class="a"><span class="thinking"><i></i><i></i><i></i></span></div>'
      : t.topic ? topicHTML(t.topic, i, t.narrowing)
      : `<div class="a">${esc(t.answer).replace(/\[#(\d+)\]/g, '<span class="cite" data-act="entry" data-id="$1">[#$1]</span>')}</div>
         <div class="mode">${t.mode === 'ai' || t.mode === 'claude' ? `Answered by ${esc(t.by || 'Claude')} from ${t.sources.length} entries` : t.mode === 'error' ? '' : `Offline recall over ${t.sources.length} entries · turn on the AI layer for a written answer (see Doors)`}${t.period ? ` · ${esc(t.period)}` : ''}</div>
         <div class="sources">${t.sources.slice(0, 6).map(mini).join('')}</div>`}</div>`).join('');
}

// What do I have on X: everything on a topic, grouped, with ways to narrow it
const cites = (s) => esc(s).replace(/\[#(\d+)\]/g, '<span class="cite" data-act="entry" data-id="$1">[#$1]</span>');
function topicHTML(tp, i, busy) {
  const chip = (label, n, attrs) => `<button class="chip" data-act="topic" data-i="${i}" ${attrs}>${esc(label)}${n != null ? ` <span class="n">${n}</span>` : ''}</button>`;
  const crumbs = [`<b>${esc(tp.terms.join(' or '))}</b>`,
    ...tp.and.map((a, j) => `<span class="crumb">+ ${esc(a.replace(/\|/g, ' or '))} <button class="x" data-act="topic" data-i="${i}" data-drop="${j}" aria-label="Remove ${esc(a)}">✕</button></span>`),
    ...(tp.kind ? [`<span class="crumb">${esc((tp.facets.kinds.find((k) => k.key === tp.kind) || {}).label || tp.kind)} only <button class="x" data-act="topic" data-i="${i}" data-kind="" aria-label="All kinds">✕</button></span>`] : []),
    ...(tp.year ? [`<span class="crumb">${esc(tp.year)} <button class="x" data-act="topic" data-i="${i}" data-year="" aria-label="All years">✕</button></span>`] : [])];
  const narrowing = [
    ...tp.angles.map((a) => chip(a.label, a.n, `data-add="${esc(a.terms.join('|'))}"`)),
    ...(tp.angles.length ? [] : tp.facets.themes.map((x) => chip(x.term, x.n, `data-add="${esc(x.term)}"`)))];
  const kinds = tp.kind ? [] : tp.facets.kinds.map((k) => chip(k.label, k.n, `data-kind="${esc(k.key)}"`));
  const years = tp.year ? [] : tp.facets.years.slice(0, 12).map((y) => chip(y.year, y.n, `data-year="${esc(y.year)}"`));
  const row = (f) => `<button class="topic-item" data-act="entry" data-id="${f.id}">
      <span class="ti-head"><span class="ti-title">${esc(f.title || f.excerpt || '')}</span><span class="muted ti-day">${esc(fmtDay(f.day))}${f.about ? '' : ' · mentions it'}</span></span>
      <span class="ti-snip muted">${esc(f.snippet)}</span></button>`;
  return `<div class="a topic${busy ? ' busy' : ''}">
    <p class="topic-crumbs">${crumbs.join(' ')}</p>
    <p>${cites(tp.summary)}</p>
    ${tp.question ? `<p class="topic-q">${esc(tp.question)}</p>` : ''}
    ${tp.total && (narrowing.length || kinds.length || years.length) ? `<div class="topic-narrow">
      ${tp.broad ? `<p class="muted">That's a lot. Narrow it down:</p>` : ''}
      ${narrowing.length ? `<div class="chips"><span class="chips-label">${tp.angles.length ? 'Angles' : 'Often with it'}</span>${narrowing.join('')}</div>` : ''}
      ${kinds.length ? `<div class="chips"><span class="chips-label">Kind</span>${kinds.join('')}</div>` : ''}
      ${years.length > 1 ? `<div class="chips"><span class="chips-label">Year</span>${years.join('')}</div>` : ''}
    </div>` : ''}
    ${tp.related.length ? `<div class="chips"><span class="chips-label">Also look for</span>${tp.related.map((r) => chip(r.term, r.n, `data-or="${esc(r.term)}"`)).join('')}</div>` : ''}
    ${tp.groups.map((g) => `<section class="topic-group"><h4>${esc(g.label)} <span class="n">${g.n}</span></h4>
      ${g.items.map(row).join('')}
      ${g.more ? `<button class="btn small ghost" data-act="topic" data-i="${i}" data-kind="${esc(g.kind)}">Show all ${g.n}</button>` : ''}</section>`).join('')}
    <div class="mode">${tp.mode === 'ai' ? `Overview by ${esc(tp.by || 'AI')}` : 'Found offline · turn on the AI layer for an overview and smarter angles (see Doors)'}</div>
  </div>`;
}
async function narrowTopic(el) {
  const item = state.thread[+el.dataset.i];
  if (!item?.topic || item.narrowing) return;
  const tp = item.topic;
  let q = tp.terms.join('|'), and = [...tp.and], kind = tp.kind || '', year = tp.year || '';
  if (el.dataset.add) and.push(el.dataset.add);
  if (el.dataset.drop != null) and.splice(+el.dataset.drop, 1);
  if (el.dataset.or) q += `|${el.dataset.or}`;
  if (el.dataset.kind != null) kind = el.dataset.kind;
  if (el.dataset.year != null) year = el.dataset.year;
  item.narrowing = true;
  renderThread();
  try {
    const p = new URLSearchParams({ q, and: and.join(','), kind, year });
    item.topic = await api(`/api/topic?${p}`);
  } catch (e) { toast(e.message); }
  item.narrowing = false;
  renderThread();
}

// Insights: is this working?
async function viewInsights() {
  const d = await api('/api/insights');
  const cal = d.calibration, st = d.stats;
  const last30 = d.activity.slice(-30).filter((x) => x.count).length;
  view.innerHTML = `
    <div class="page-head"><h1>Insights</h1><p class="lede">Not how much you use it, but whether it gives back: loops closed, forecasts graded, ideas returning.</p></div>
    <div class="tiles">
      ${tile('Entries', st.total_entries, st.first_entry ? `since ${fmtDay(st.first_entry)}` : '')}
      ${tile('Active days', `${last30}/30`, 'days with at least one capture')}
      ${tile('Loops closed', d.loops.closed_30, `of ${d.loops.opened_30} opened, last 30 days`)}
      ${tile('Time to close', d.loops.median_days_to_close ?? '–', 'median days, last 30 days')}
      ${tile('Calibration', cal.brier ?? '–', cal.n ? `Brier over ${cal.n} graded forecasts; lower is better, 0.25 = coin flip` : 'grade a prediction to start')}
      ${tile('Things that came back', d.engagement.returns_acted_30, 'letters opened, forecasts graded, notes kept, last 30 days')}
    </div>
    <div class="panels">
      <section class="panel"><h2>How calibrated are you?</h2><p class="sub">When you say 70%, does it happen 70% of the time? Dots on the dashed line are perfect calibration.</p>
        ${cal.n ? calibrationChart(cal) : '<p class="empty">No graded predictions yet.</p>'}
        ${cal.verdict ? `<div class="verdict">${esc(cal.verdict)}</div>` : ''}</section>
      <section class="panel"><h2>What's on your mind</h2><p class="sub">Mentions per tag: the previous 30 days compared with the last 30.</p>
        ${d.themes.length ? themesChart(d.themes) : '<p class="empty">Use #tags and themes will appear.</p>'}</section>
      <section class="panel"><h2>Loops opened and closed</h2><p class="sub">Per week, last 8 weeks. Closing keeps pace with opening when the system is healthy.</p>
        ${loopsChart(d.loop_weeks)}</section>
      <section class="panel"><h2>Who shows up</h2><p class="sub">People you've mentioned in the last 90 days.</p>
        ${d.people.length ? `<ul class="people">${d.people.map((p) => `<li><span class="person" data-act="tag" data-tag="@${esc(p.person)}">@${esc(p.person)}</span><span class="n">${p.n} · last ${esc(p.last)}</span></li>`).join('')}</ul>` : '<p class="empty">Mention people with @name.</p>'}
        <h2 style="margin-top:22px">Where you capture from</h2><p class="sub">Last 90 days, by door.</p>${sourcesChart(d.sources)}</section>
    </div>`;
}
const tile = (label, value, sub) => `<div class="tile"><div class="eyebrow">${esc(label)}</div><div class="v">${esc(value)}</div><div class="s">${esc(sub)}</div></div>`;

const barPath = (x, y, w, h, r = 4) => {
  if (h <= 0) return '';
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
};
const hbarPath = (x, y, w, h, r = 4) => {
  if (w <= 0) return '';
  r = Math.min(r, h / 2, w);
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
};
const table = (head, rows) => `<details class="table"><summary>View as table</summary><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead>
  <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></details>`;

function calibrationChart(cal) {
  const W = 360, H = 270, m = { l: 40, r: 14, t: 12, b: 38 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const x = (v) => m.l + v * iw, y = (v) => m.t + (1 - v) * ih;
  let g = '';
  for (const v of [0, 0.25, 0.5, 0.75, 1]) {
    g += `<line class="grid" x1="${x(0)}" x2="${x(1)}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${v * 100}%</text>`;
    g += `<text x="${x(v)}" y="${H - m.b + 16}" text-anchor="middle">${v * 100}%</text>`;
  }
  const dots = cal.buckets.map((b) => {
    const r = Math.max(4.5, 3 + 1.8 * Math.sqrt(b.n));
    const tip = `<b>Calls in the ${esc(b.range)} range</b><br>You said ${pct(b.mean_p)} on average<br>It happened ${pct(b.freq)} of the time<br>${b.n} prediction${b.n === 1 ? '' : 's'}`;
    return `<circle cx="${x(b.mean_p)}" cy="${y(b.freq)}" r="${r}" fill="var(--ahead)" stroke="var(--surface)" stroke-width="2"/>
      <circle class="hit" cx="${x(b.mean_p)}" cy="${y(b.freq)}" r="${r + 9}" data-tip="${esc(tip)}"/>`;
  }).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Calibration: stated probability against how often it happened">
    ${g}<line class="axis" x1="${x(0)}" x2="${x(1)}" y1="${y(0)}" y2="${y(0)}"/>
    <line class="ref" x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}"/>
    <text class="lbl" x="${x(0.62)}" y="${y(0.62) - 8}" transform="rotate(-36 ${x(0.62)} ${y(0.62) - 8})" text-anchor="middle">perfect calibration</text>
    ${dots}
    <text x="${m.l + iw / 2}" y="${H - 4}" text-anchor="middle">What you said</text>
    <text x="12" y="${m.t + ih / 2}" text-anchor="middle" transform="rotate(-90 12 ${m.t + ih / 2})">What happened</text></svg>
    ${table(['Range', 'Said (avg)', 'Happened', 'n'], cal.buckets.map((b) => [b.range, pct(b.mean_p), pct(b.freq), b.n]))}`;
}

function themesChart(themes) {
  const rows = themes.slice(0, 8);
  // the tag names get as much room as the longest needs (about 7 units a letter at 12px), up to 45%
  // of the width; a name longer than that is shortened, and the tooltip and table give it in full
  const W = 360, rowH = 28, CH = 7, room = Math.floor(W * 0.45);
  const longest = Math.max(4, ...rows.map((r) => r.tag.length + 1));
  const m = { l: Math.min(room, longest * CH + 14), r: 18, t: 30, b: 24 };
  const fit = Math.floor((m.l - 14) / CH);
  const name = (t) => ('#' + t).length > fit ? ('#' + t).slice(0, fit - 1) + '…' : '#' + t;
  const H = m.t + rows.length * rowH + m.b, iw = W - m.l - m.r;
  const max = Math.max(1, ...rows.map((r) => Math.max(r.now, r.before)));
  const nice = max <= 5 ? 5 : Math.ceil(max / 5) * 5;
  const x = (v) => m.l + (v / nice) * iw;
  let g = '';
  for (let v = 0; v <= nice; v += nice / 5) g += `<line class="grid" x1="${x(v)}" x2="${x(v)}" y1="${m.t - 6}" y2="${H - m.b}"/><text x="${x(v)}" y="${H - m.b + 15}" text-anchor="middle">${v}</text>`;
  const marks = rows.map((r, i) => {
    const cy = m.t + i * rowH + rowH / 2;
    const tip = `<b>#${esc(r.tag)}</b><br>Previous 30 days: ${r.before}<br>Last 30 days: ${r.now}`;
    return `<text class="lbl" x="${m.l - 10}" y="${cy + 4}" text-anchor="end">${esc(name(r.tag))}</text>
      <line x1="${x(r.before)}" x2="${x(r.now)}" y1="${cy}" y2="${cy}" stroke="var(--line-strong)" stroke-width="2"/>
      <circle cx="${x(r.before)}" cy="${cy}" r="5" fill="var(--back)" stroke="var(--surface)" stroke-width="2"/>
      <circle cx="${x(r.now)}" cy="${cy}" r="5" fill="var(--ahead)" stroke="var(--surface)" stroke-width="2"/>
      <rect class="hit" x="0" y="${cy - rowH / 2}" width="${W}" height="${rowH}" data-tip="${esc(tip)}"/>`;
  }).join('');
  return `<div class="legend"><span class="key"><i style="background:var(--back)"></i>Previous 30 days</span><span class="key"><i style="background:var(--ahead)"></i>Last 30 days</span></div>
    <svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Tag mentions, previous 30 days compared with the last 30">${g}${marks}</svg>
    ${table(['Tag', 'Previous 30 days', 'Last 30 days'], rows.map((r) => ['#' + r.tag, r.before, r.now]))}`;
}

function loopsChart(weeks) {
  const W = 360, H = 220, m = { l: 30, r: 8, t: 12, b: 30 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const max = Math.max(1, ...weeks.flatMap((w) => [w.opened, w.closed]));
  const nice = max <= 4 ? 4 : Math.ceil(max / 4) * 4;
  const y = (v) => m.t + ih - (v / nice) * ih;
  const band = iw / weeks.length, bw = Math.min(14, (band - 10) / 2);
  let g = '';
  for (let v = 0; v <= nice; v += nice / 4) g += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.l - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const bars = weeks.map((w, i) => {
    const cx = m.l + i * band + band / 2;
    const x1 = cx - bw - 1, x2 = cx + 1; // 2px gap between the pair
    const tip = `<b>Week of ${esc(w.label)}</b><br>Opened: ${w.opened}<br>Closed: ${w.closed}`;
    return `<path d="${barPath(x1, y(w.opened), bw, y(0) - y(w.opened))}" fill="var(--back)"/>
      <path d="${barPath(x2, y(w.closed), bw, y(0) - y(w.closed))}" fill="var(--ahead)"/>
      ${i % 2 === weeks.length % 2 ? '' : `<text x="${cx}" y="${H - m.b + 16}" text-anchor="middle">${esc(w.label)}</text>`}
      <rect class="hit" x="${m.l + i * band}" y="${m.t}" width="${band}" height="${ih}" data-tip="${esc(tip)}"/>`;
  }).join('');
  return `<div class="legend"><span class="key"><i style="background:var(--back)"></i>Opened</span><span class="key"><i style="background:var(--ahead)"></i>Closed</span></div>
    <svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Loops opened and closed per week">${g}<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${y(0)}" y2="${y(0)}"/>${bars}</svg>
    ${table(['Week of', 'Opened', 'Closed'], weeks.map((w) => [w.label, w.opened, w.closed]))}`;
}

function sourcesChart(sources) {
  const rows = Object.entries(sources).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return '<p class="empty">Nothing in the last 90 days.</p>';
  const W = 360, rowH = 24, m = { l: 64, r: 36 };
  const H = rows.length * rowH, iw = W - m.l - m.r, max = Math.max(...rows.map((r) => r[1]));
  const names = { web: 'Browser', phone: 'Phone', cli: 'Terminal', claude: 'Claude', shortcut: 'Shortcut', bookmarklet: 'Bookmarklet' };
  const marks = rows.map(([s, n], i) => {
    const y = i * rowH + 5, w = (n / max) * iw;
    return `<text class="lbl" x="${m.l - 10}" y="${y + 12}" text-anchor="end">${esc(names[s] || s)}</text>
      <path d="${hbarPath(m.l, y, w, 14)}" fill="var(--ahead)"/><text x="${m.l + w + 6}" y="${y + 11.5}">${n}</text>`;
  }).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Captures by source">${marks}</svg>`;
}

// Doors: one brain, many ways in
async function viewDoors() {
  const d = await api('/api/doors');
  const origin = location.origin;
  const paired = !!localStorage.getItem(KEY);
  const mark = `javascript:(()=>{window.open('${origin}/?capture='+encodeURIComponent(document.title+' '+location.href),'memodr','width=560,height=680')})()`;
  const curl = `curl -X POST ${d.lan_url || origin}/api/capture \\\n  -H 'X-Memodr-Key: ${d.key || '<pairing key>'}' \\\n  -H 'Content-Type: text/plain' \\\n  --data 'Captured from anywhere #inbox'`;
  view.innerHTML = `
    <div class="page-head"><h1>Doors</h1><p class="lede">One brain, many ways in. Everything below writes to the same file: <code>${esc(d.demo ? 'data/demo.db' : 'data/memodr.db')}</code>.</p></div>
    <div class="doors">
      <div class="door"><div class="icon">🖥</div><h3>This computer</h3><p>The full app, in any browser. Press <kbd>N</kbd> anywhere to capture.</p>${code(d.local_url)}</div>
      <div class="door"><div class="icon">📱</div><h3>Phone and tablet</h3>
        ${d.lan_url ? `<p>On the same Wi-Fi, open this address, enter the pairing key, then <b>Share → Add to Home Screen</b> so it works like an app. Captures made offline sync when you reconnect.</p>${code(d.lan_url)}
          ${d.key ? `<p>Pairing key:</p>${code(d.key)}` : `<p>${paired ? '✓ This device is paired.' : 'This device needs the pairing key.'}</p>`}`
          : `<p>Phones and tablets can't get in yet: Memodr only listens to this computer.</p>
             ${d.key ? (d.network ? `<p><button class="btn primary" data-act="phone-on">Let my phone in</button></p>
             <p class="muted" style="font-size:13px">Your phone then needs the pairing key shown here, and the same Wi-Fi as this computer. If your computer asks whether Python may accept incoming connections, choose <b>Allow</b>.</p>`
               : `<p class="muted">This computer isn't on a Wi-Fi network right now. Join one, then come back here.</p>`) : ''}
             <p class="muted" style="font-size:13px">Away from home, run it on an always-on machine and connect over Tailscale.</p>`}
        ${d.lan_url && d.key && !d.lan_fixed ? `<p><button class="btn small ghost" data-act="phone-off">Shut phones out again</button></p>` : ''}</div>
      <div class="door"><div class="icon">⌨︎</div><h3>Terminal</h3><p>Capture without leaving the keyboard, and get your brief in the shell.</p>
        ${code(`cd ${d.root}\nbin/memodr add "need to call mum by friday #family"${d.demo ? ' --demo' : ''}\nbin/memodr today${d.demo ? ' --demo' : ''}\nbin/memodr ask "what was I doing a year ago?"${d.demo ? ' --demo' : ''}`)}</div>
      <div class="door"><div class="icon">✳︎</div><h3>Claude (MCP)</h3><p>Let Claude read and write your brain: “what's on my plate today?”, “remember that…”, “what did I think about this last spring?”</p>
        ${code(d.mcp)}<p class="muted" style="font-size:13px">Works in Claude Code and any MCP client. In Claude Desktop, add the same command under Settings → Developer.</p></div>
      <div class="door"><div class="icon">🔖</div><h3>Any web page</h3><p>Drag this to your bookmarks bar. Clicking it on any page opens a capture with the title and link filled in.</p>
        <a class="btn bookmarklet" href="${esc(mark)}" onclick="event.preventDefault();alert('Drag this button to your bookmarks bar.')">◐ Save to Memodr</a></div>
      <div class="door"><div class="icon">⤴︎</div><h3>Share sheet and Shortcuts</h3><p>On iPhone, make a Shortcut that receives Share Sheet text and runs <b>Get Contents of URL</b>: POST, header <code>X-Memodr-Key</code>, and the text as the body. Same as:</p>${code(curl)}</div>
      <div class="door"><div class="icon">✦</div><h3>AI layer (optional)</h3>
        <p><span class="status-dot ${d.llm ? 'on' : 'off'}"></span>${d.llm ? `On: ${esc(d.llm_name)}, ${esc(d.llm_where)}. It reads each capture for promises and forecasts the rules miss, and writes answers in Ask.` : 'Off. Memodr works fully without it. Turn it on to have a model find promises and forecasts the rules miss, and write answers with sources in Ask.'}</p>
        ${d.llm ? '' : `<p>Use a model on this computer (nothing leaves it), or a service. Copy <code>ai-settings.example.txt</code> to <code>ai-settings.txt</code> in your Memodr folder, pick one, and start Memodr again. Or from a terminal:</p>
        ${code(`bin/memodr serve --provider ollama      # or lmstudio: local, private\nbin/memodr serve --provider openai --model NAME   # also gemini, openrouter\nbin/memodr serve --llm                  # Claude: pip install anthropic, ant auth login`)}`}</div>
      <div class="door"><div class="icon">⇩</div><h3>Your data</h3><p>One SQLite file you own. Export everything as JSON at any time: entries, loops, predictions, letters, events.</p>
        <button class="btn" data-act="export">Download export</button></div>
    </div>`;
}
const code = (text) => `<div class="code">${esc(text)}<button class="btn small copy" data-act="copy" data-copy="${esc(text)}">Copy</button></div>`;

// ── rail footer ────────────────────────────────────────────────────────────
// ── History: every entry by year, month and day ───────────────────────────
const HIST = 'memodr.history', HIST_KIND = 'memodr.history.kind';
const narrow = () => matchMedia('(max-width: 860px)').matches;
state.hist = { data: null, open: new Set(), days: new Map(), on: null };
function setHistory(show) {
  const h = $('#history');
  h.hidden = !show;
  $('.app').classList.toggle('with-history', show);
  $$('[data-act="history"]').forEach((b) => b.setAttribute('aria-expanded', String(show)));
  if (!narrow()) localStorage.setItem(HIST, show ? '1' : '0');
  if (show) loadHistory().catch((e) => toast(e.message));
}
async function loadHistory() {
  const kind = localStorage.getItem(HIST_KIND) || 'all';
  const data = await api(`/api/history?kind=${encodeURIComponent(kind)}`);
  const first = !state.hist.data;
  state.hist.data = data;
  state.hist.days.clear();
  if (first && data.years[0]) {  // start with the newest year and month open
    state.hist.open.add(`y${data.years[0].year}`);
    state.hist.open.add(`m${data.years[0].months[0].month}`);
  }
  renderHistory();
  for (const k of state.hist.open) if (k.startsWith('d')) fillDay(k.slice(1));
}
function renderHistory() {
  const { data, open } = state.hist, h = $('#history');
  const o = (k) => (open.has(k) ? ' open' : '');
  const n = (x) => `<span class="n">${x}</span>`;
  const today = todayStr();
  h.innerHTML = `<div class="hist-head"><h2>History</h2><button class="btn ghost small" data-act="history-close" aria-label="Close history">✕</button></div>
    <select class="hist-kind" aria-label="Show">${data.kinds.map((k) => `<option value="${k.key}"${k.key === data.kind ? ' selected' : ''}>${esc(k.label)} (${k.n})</option>`).join('')}</select>
    ${data.years.length ? data.years.map((y) => `<details class="yr" data-k="y${y.year}"${o(`y${y.year}`)}><summary>${y.year}${n(y.n)}</summary>
      ${y.months.map((m) => `<details class="mo" data-k="m${m.month}"${o(`m${m.month}`)}><summary>${esc(m.label)}${n(m.n)}</summary>
        ${m.days.map((d) => `<details class="dy${d.date === today ? ' today' : ''}" data-k="d${d.date}"${o(`d${d.date}`)}><summary>${esc(fmtDay(d.date))}${n(d.n)}</summary><div class="hist-items" id="hd-${d.date}"></div></details>`).join('')}
      </details>`).join('')}</details>`).join('') : '<p class="empty">Nothing here yet.</p>'}`;
}
async function fillDay(date) {
  const box = $(`#hd-${date}`);
  if (!box) return;
  let res = state.hist.days.get(date);
  if (!res) {
    box.innerHTML = '<div class="hist-more muted">Loading…</div>';
    res = await api(`/api/history?day=${date}&kind=${encodeURIComponent(state.hist.data.kind)}`);
    state.hist.days.set(date, res);
  }
  box.innerHTML = res.entries.map((e) => `<button class="hist-item${state.hist.on === e.id ? ' on' : ''}" data-act="hist-entry" data-id="${e.id}">
      <span class="tm">${esc(e.time)}</span><span class="tt">${esc(e.title || e.text || '(empty)')}</span>${!['note', 'answer'].includes(e.kind) ? `<span class="k">· ${esc(e.kind)}</span>` : ''}</button>`).join('')
    + `<div class="hist-more"><a href="#/past?day=${date}">See the day in Past</a></div>`;
}
$('#history').addEventListener('toggle', (ev) => {
  const d = ev.target, k = d.dataset?.k;
  if (!k) return;
  if (d.open) state.hist.open.add(k); else state.hist.open.delete(k);
  if (d.open && k.startsWith('d')) fillDay(k.slice(1)).catch((e) => toast(e.message));
}, true);
$('#history').addEventListener('change', (ev) => {
  if (!ev.target.classList.contains('hist-kind')) return;
  localStorage.setItem(HIST_KIND, ev.target.value);
  loadHistory().catch((e) => toast(e.message));
});
if (!narrow() && localStorage.getItem(HIST) === '1') setHistory(true);
window.addEventListener('hashchange', () => { if (narrow() && !$('#history').hidden) setHistory(false); });  // on a phone, going somewhere closes it

function railFoot(st) {
  if (!st) return;
  $('#rail-foot').innerHTML = `<b>${st.total_entries}</b> entries${st.first_entry ? ` since ${esc(fmtDay(st.first_entry))}` : ''}<br>
    <b>${st.open_loops}</b> open loops · <b>${st.loops_closed_week}</b> closed this week<br>
    active <b>${st.active_days_14}</b> of the last 14 days<br>
    <button class="linkish" data-act="welcome-show">Help: show the welcome again</button>`;
}

// ── one click handler for every action ─────────────────────────────────────
document.addEventListener('click', async (ev) => {
  const el = ev.target.closest('[data-act]');
  if (!el) return;
  if (ev.target.closest('a[href]') && !ev.target.closest('a[href]').dataset.act) return; // real links win
  if (el.classList.contains('bookmarklet')) return;
  ev.preventDefault();
  const id = el.dataset.id, card = el.closest('[data-card]');
  try {
    switch (el.dataset.act) {
      case 'compose': openSheet(); break;
      case 'history': setHistory($('#history').hidden); break;
      case 'history-close': setHistory(false); break;
      case 'hist-entry':
        state.hist.on = Number(id);
        $$('.hist-item.on').forEach((b) => b.classList.toggle('on', false));
        el.classList.add('on');
        await openEntry(id);
        break;
      case 'close': closeOverlays(); break;
      case 'entry': await openEntry(id); break;
      case 'reflect': openSheet({ ref: id }); break;
      case 'tag': location.hash = `#/past?tag=${encodeURIComponent(el.dataset.tag)}`; break;
      case 'day': location.hash = `#/past?day=${el.dataset.date}`; break;
      case 'clear-filter': location.hash = '#/past'; break;
      case 'more': el.disabled = true; await loadTimeline(false); break;
      case 'ask': await runAsk(el.dataset.q); break;
      case 'loop': {
        const action = el.dataset.action;
        el.disabled = true;
        const l = await api(`/api/loops/${id}`, { body: { action, days: Number(el.dataset.days) || undefined } });
        toast({ done: `✓ Closed: ${trim(l.text, 50)}`, drop: 'Let go. It stays in your history.', snooze: `Back ${Number(el.dataset.days) === 7 ? 'next week' : 'tomorrow'}.`,
          touch: "Kept. It won't ask again for three weeks.", reopen: 'Reopened.' }[action]);
        if (!$('#drawer').hidden && !card?.closest('.face')) { await openEntry(l.entry_id); break; }
        if (action === 'reopen' && state.view === 'ahead') { await viewAhead(); break; }
        removeCard(card);
        break;
      }
      case 'grade': {
        const outcome = { yes: true, no: false, void: null }[el.dataset.outcome];
        const r = await api(`/api/predictions/${id}`, { body: { outcome } });
        if (card) {
          $('.actions', card).outerHTML = `<div class="verdict" style="margin-top:12px">${esc(r.message)}${r.calibration.n ? `<div class="muted" style="font-size:13px;margin-top:4px">Calibration across ${r.calibration.n} forecasts: Brier ${r.calibration.brier}</div>` : ''}</div>`;
          setTimeout(() => removeCard(card), 4200);
        } else toast(r.message);
        break;
      }
      case 'open-capsule': {
        const c = await api(`/api/capsules/${id}/open`, { body: {} });
        const letter = `<div class="letter">${rich(c.text)}</div>`;
        const replyBtn = `<button class="btn" data-act="reflect" data-id="${el.dataset.entry}">↳ Write back to past you</button>`;
        if (card && $('.letter-slot', card)) {
          state.seen.set(Number(el.dataset.entry), { id: Number(el.dataset.entry), text: c.text, ago: c.written });
          $('.letter-slot', card).innerHTML = letter;
          $('.actions', card).innerHTML = `${replyBtn}<button class="btn ghost" data-act="dismiss">Put it away</button>`;
        } else {
          await openEntry(el.dataset.entry);
          $('#drawer .full').insertAdjacentHTML('afterend', `<h4>The letter</h4>${letter}`);
          removeCard(card);
        }
        break;
      }
      case 'dismiss': removeCard(card); break;
      case 'ep': {
        el.disabled = true;
        const r = await api(`/api/episodes/${id}`, { body: { action: el.dataset.action } });
        if (r.action === 'played' && card) {
          state.seen.set(r.entry_id, { id: r.entry_id, kind: 'episode', ago: 'just now', title: $('.ep-title', card).textContent, text: $('.ep-meta', card).textContent.split(' · ')[0] });
          $('.actions', card).outerHTML = `<div class="actions"><span class="saved">✓ In Memodr today</span>
            <button class="btn small" data-act="reflect" data-id="${r.entry_id}">↳ A thought from it?</button>
            <button class="btn small ghost" data-act="ep-done">Done</button></div>`;
          break;
        }
        toast(r.message);
        dropEp(card);
        break;
      }
      case 'ep-done': dropEp(card); break;
      case 'deck': {
        el.disabled = true;
        const fromThread = el.closest('.pull');
        const r = await api(`/api/deck/${id}`, { body: { action: el.dataset.action, when: el.dataset.when, comment: typedComment(el) } });
        if (fromThread) { toast(r.message); state.deck = r.deck; renderDeck(); break; }
        renderDeck(r);
        if (el.dataset.action === 'back') renderPile(await api('/api/pile'));  // it's on the To read pile now
        break;
      }
      case 'pile': {
        el.disabled = true;
        const row = el.closest('.pile-item');
        const cf = row && $('.comment-form', row);
        const r = await api(`/api/pile/${id}`, { body: { action: el.dataset.action, comment: typedComment(el) } });
        celebrate(r);
        if (el.dataset.action === 'read' && row) {
          $('.actions', row).outerHTML = `<div class="actions"><span class="saved">✓ Read${r.points ? ` · +${r.points}` : ''}</span>
            ${r.entry_id ? `<button class="btn small ghost" data-act="entry" data-id="${r.entry_id}">Open in Memodr</button>` : ''}
            <button class="btn small ghost" data-act="pile-done">Done</button></div>`;
          if (cf) { cf.remove(); }
          row.insertAdjacentHTML('beforeend', commentForm('pile', id, cf && $('textarea', cf).value.trim() ? 'Anything to add?' : 'What did you make of it?', 'Your thoughts on it'));
          if (cf && $('textarea', cf).value.trim()) $('.kept', row).textContent = '✓ Your comment is kept with it';
          break;
        }
        toast(r.message);
        dropPile(row);
        break;
      }
      case 'pile-comment': {
        const row = el.closest('.pile-item');
        if (!$('.comment-form', row)) row.insertAdjacentHTML('beforeend', commentForm('pile', id, 'Your thoughts on it…', 'Your thoughts on it'));
        $('.comment-form textarea', row).focus();
        break;
      }
      case 'pile-done': dropPile(el.closest('.pile-item')); break;
      case 'inbox-in': {
        el.disabled = true; el.textContent = 'Bringing them in…';
        const res = await api('/api/inbox', { body: { action: 'bring_in' } });
        toast(res.message);
        renderInbox(res.inbox);
        refreshFaces().catch(() => {});
        break;
      }
      case 'inbox-skip': inboxSkipped(await api('/api/inbox', { body: { action: 'skip' } })); break;
      case 'inbox-unskip': renderInbox((await api('/api/inbox', { body: { action: 'unskip', names: JSON.parse(el.dataset.names || '[]') } })).inbox); break;
      case 'inbox-open': toast((await api('/api/inbox', { body: { action: 'reveal' } })).message); break;
      case 'welcome-done': await api('/api/welcome/done', { body: {} }); renderStart(null); break;
      case 'welcome-show': await api('/api/welcome/show', { body: {} }); if (location.hash.replace(/^#\/?/, '').split('?')[0] === 'today') route(); else location.hash = '#/today'; break;
      case 'retry': location.reload(); break;
      case 'topic': await narrowTopic(el); break;
      case 'phone-on': case 'phone-off': {
        el.disabled = true;
        try { await api('/api/doors/phone', { body: { on: el.dataset.act === 'phone-on' } }); } finally { el.disabled = false; }
        await viewDoors();
        break;
      }
      case 'deck-none': renderDeck(await api('/api/deck/now', { body: { action: 'none' } })); break;
      case 'deck-next': state.deckRest = false; renderDeck(); break;
      case 'deck-rest': state.deckRest = true; renderDeck(); break;
      case 'prompt-step': stepPrompt(Number(el.dataset.step)); break;
      case 'nudge-write': writeNudge(Number(el.dataset.i)); break;
      case 'pull-write': {
        const t = state.today.threads[Number(el.dataset.i)];
        const ids = (t.entries || []).map((e) => e.id);
        openSheet({ ref: ids.length ? ids[ids.length - 1] : null, prompt: t.text });
        break;
      }
      case 'resurface': {
        const r = await api(`/api/entries/${id}/resurface`, { body: { action: el.dataset.action } });
        toast(r.message);
        removeCard(card);
        break;
      }
      case 'edit': {
        const e = await api(`/api/entries/${id}`);
        const full = $('#drawer .full');
        if (!full) break;
        full.outerHTML = `<form class="edit-form" data-id="${id}"><textarea rows="5" aria-label="Edit your note">${esc(e.text)}</textarea>
          <div class="actions"><button class="btn primary">Save</button><button type="button" class="btn ghost" data-act="entry" data-id="${id}">Cancel</button></div></form>`;
        const ta = $('#drawer .edit-form textarea');
        ta.style.height = Math.min(ta.scrollHeight + 4, innerHeight * 0.5) + 'px';
        ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
        el.remove();
        break;
      }
      case 'schedule': {
        const slot = $('#drawer .drawer-slot');
        const day = (months) => { const d = new Date(); d.setMonth(d.getMonth() + months); return d.toLocaleDateString('en-CA'); };
        const tomorrow = new Date(Date.now() + 864e5).toLocaleDateString('en-CA');
        slot.innerHTML = `<div class="schedule-row"><span class="muted">Bring it back</span>
          ${[[1, 'in a month'], [3, 'in 3 months'], [6, 'in 6 months'], [12, 'in a year']].map(([m, l]) =>
            `<button class="chip" data-act="schedule-on" data-id="${id}" data-on="${day(m)}">${l}</button>`).join('')}
          <span class="muted">or on</span><input type="date" class="schedule-date" min="${tomorrow}" aria-label="The day it comes back" data-id="${id}"></div>`;
        $('.schedule-date', slot).addEventListener('change', async (ev) => {
          if (!ev.target.value) return;
          toast((await api(`/api/entries/${id}/schedule`, { body: { on: ev.target.value } })).message);
          await openEntry(id); refreshFaces().catch(() => {});
        });
        break;
      }
      case 'schedule-on':
      case 'unschedule': {
        const on = el.dataset.act === 'unschedule' ? null : el.dataset.on;
        toast((await api(`/api/entries/${id}/schedule`, { body: { on } })).message);
        await openEntry(id); refreshFaces().catch(() => {});
        break;
      }
      case 'star': {
        const on = el.dataset.on === '1';
        const r = await api(`/api/entries/${id}/resurface`, { body: { action: on ? 'unstar' : 'star' } });
        el.dataset.on = on ? '0' : '1';
        el.classList.toggle('on', !on);
        if (el.classList.contains('btn')) el.textContent = on ? '☆ Resurface later' : '★ Resurfacing';
        toast(on ? 'It won’t come back on its own.' : 'Saved. It comes back in a week.');
        void r;
        break;
      }
      case 'copy': await navigator.clipboard.writeText(el.dataset.copy); toast('Copied'); break;
      case 'export': {
        const data = await api('/api/export');
        const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: 'application/json' })), download: `memodr-export-${todayStr()}.json` });
        a.click();
        break;
      }
    }
  } catch (e) {
    if (e.message !== 'unpaired') toast(`Something went wrong: ${e.message}`);
    el.disabled = false;
  }
});

// tooltips for chart marks
const tip = $('#tooltip');
document.addEventListener('pointerover', (e) => {
  const t = e.target.closest('[data-tip]');
  if (!t) return;
  tip.innerHTML = t.dataset.tip;
  tip.hidden = false;
});
document.addEventListener('pointermove', (e) => {
  if (tip.hidden) return;
  if (!e.target.closest('[data-tip]')) { tip.hidden = true; return; }
  const pad = 14, r = tip.getBoundingClientRect();
  let x = e.clientX + pad, y = e.clientY + pad;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - pad;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
});
document.addEventListener('pointerout', (e) => { if (e.target.closest('[data-tip]') && !e.relatedTarget?.closest?.('[data-tip]')) tip.hidden = true; });

// keyboard: N to capture, Esc to close
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const overlay = !$('#drawer').hidden || !$('#sheet').hidden;
    if (!overlay && !$('#history').hidden && narrow()) setHistory(false);
    closeOverlays();
    return;
  }
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'n' || e.key === 'c') { e.preventDefault(); openSheet(); }
  if (e.key === 'h') { e.preventDefault(); setHistory($('#history').hidden); }
  if (e.key === '/') { e.preventDefault(); location.hash = '#/past'; setTimeout(() => $('#search')?.focus(), 80); }
});

// ── boot ───────────────────────────────────────────────────────────────────
window.addEventListener('hashchange', route);
window.addEventListener('online', flushQueue);
if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
setQueue(queue());
if (queue().length) { $('#sync').dataset.was = '1'; flushQueue(); }
route().then(() => {
  // arriving from the bookmarklet or a share link: ?capture=… or ?text=…
  const p = new URLSearchParams(location.search);
  const pre = [p.get('capture'), p.get('text'), p.get('url')].filter(Boolean).join(' ');
  if (pre) {
    history.replaceState(null, '', location.pathname + location.hash);
    openSheet({ prefill: pre + ' ' });
  }
});
