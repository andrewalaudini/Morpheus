// Shared by the dashboard and settings pages: icons, helpers, in-app windows and notices.

// Icons: Lucide (ISC license), inlined so the page needs no extra requests
var ICONS = {
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" x2="9" y1="12" y2="12"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  pill: '<path d="m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7Z"/><path d="m8.5 8.5 7 7"/>',
  source: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
  meal: '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  undo: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  printer: '<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect width="12" height="8" x="6" y="14"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
};
function icon(name, cls) {
  return '<svg class="icon' + (cls ? ' ' + cls : '') + '" viewBox="0 0 24 24" aria-hidden="true">' + ICONS[name] + '</svg>';
}
document.querySelectorAll('[data-icon]').forEach(function(el) { el.innerHTML = icon(el.dataset.icon) + el.innerHTML; });

var WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

// ── helpers ──

function escapeHtml(text) {
  var d = document.createElement('div');
  d.appendChild(document.createTextNode(text == null ? '' : text));
  return d.innerHTML;
}
function api(url, options) {
  return fetch(url, options).then(function(r) {
    if (r.status === 401) { window.location.href = '/login'; throw new Error('Not logged in'); }
    return r.json().then(function(data) { return { ok: r.ok, data: data }; });
  });
}
function postJson(url, body, method) {
  return api(url, { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}
function doLogout() { fetch('/api/logout', { method: 'POST' }).then(function() { window.location.href = '/login'; }); }
function isoDate(d) {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function parseIso(s) { var p = s.split('-'); return new Date(+p[0], +p[1] - 1, +p[2]); }
function nowMinutes() { var n = new Date(); return n.getHours() * 60 + n.getMinutes(); }
function nowHHMM() { var n = new Date(); return String(n.getHours()).padStart(2, '0') + ':' + String(n.getMinutes()).padStart(2, '0'); }
function toMin(hhmm) { var p = hhmm.split(':'); return +p[0] * 60 + +p[1]; }
function prettyTime(hhmm) {
  var m = toMin(hhmm), h = Math.floor(m / 60), mm = String(m % 60).padStart(2, '0');
  return ((h + 11) % 12 + 1) + ':' + mm + (h < 12 ? ' am' : ' pm');
}
function prettyDate(iso) { return parseIso(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
function daysBetween(a, b) { return Math.round((parseIso(b) - parseIso(a)) / 86400000); }
function toggle(id, btn) { document.getElementById(id).classList.toggle('open'); if (btn) btn.classList.toggle('open'); }
function groupByTime(doses) {
  var groups = [];
  doses.forEach(function(d) {
    var last = groups[groups.length - 1];
    if (last && last.time === d.time) last.doses.push(d); else groups.push({ time: d.time, doses: [d] });
  });
  return groups;
}
function sourceHtml(quote, id) {
  return '<button class="source-btn" onclick="toggle(\'' + id + '\')">' + icon('source') + 'See the source</button>' +
    '<div class="quote" id="' + id + '">“' + escapeHtml(quote) + '”</div>';
}

// ── in-app windows and notices ──

function openModal(html, wide) {
  var body = document.getElementById('modal-body');
  body.className = 'modal' + (wide ? ' wide' : '');
  body.innerHTML = html;
  document.getElementById('modal').classList.add('open');
  var first = body.querySelector('input, select');
  if (first) first.focus();
}
function closeModal() { document.getElementById('modal').classList.remove('open'); }
document.addEventListener('keydown', function(e) { if (e.key === 'Escape') closeModal(); });
var confirmAction = null;
function confirmModal(title, text, label, onConfirm) {
  confirmAction = onConfirm;
  openModal('<h2>' + escapeHtml(title) + '</h2><p class="muted">' + escapeHtml(text) + '</p>' +
    '<div class="modal-actions"><button class="btn btn-ghost" onclick="closeModal()">Cancel</button>' +
    '<button class="btn btn-danger" onclick="var f = confirmAction; closeModal(); f();">' + escapeHtml(label) + '</button></div>');
}
var toastTimer = null;
function toast(text) {
  var el = document.getElementById('toast');
  el.textContent = text; el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function() { el.classList.remove('show'); }, 2600);
}
function modalError(text) {
  var el = document.getElementById('modal-error');
  if (el) { el.textContent = text; el.className = 'msg error visible'; } else { toast(text); }
}
