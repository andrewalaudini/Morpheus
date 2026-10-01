// The medication list with add / remove / held-back windows. Used on the settings page.
// Expects the page to define state.meds and loadAll().

// ── medications ──

function medLine(m) {
  var today = isoDate(new Date());
  var how = m.weekday != null ? 'every ' + WEEKDAYS[m.weekday] : m.times_per_day === 1 ? 'once a day' : m.times_per_day + '× a day';
  var when = 'ongoing';
  if (m.start_date && m.start_date > today) when = 'starts ' + prettyDate(m.start_date);
  else if (m.end_date) {
    var left = daysBetween(today, m.end_date) + 1;
    when = left <= 0 ? 'finished' : '<span class="soon">' + (left === 1 ? 'last day today' : left + ' days left') + '</span>';
  }
  return [m.dose, how].filter(Boolean).map(escapeHtml).join(' · ') + ' · ' + when;
}
function renderMeds() {
  var list = document.getElementById('med-list');
  if (!state.meds.length) { list.innerHTML = '<li class="empty">No medications yet. Add your first one.</li>'; return; }
  list.innerHTML = state.meds.map(function(m) {
    var tags = m.rules_ready ? (m.rule_tags || []).map(function(t) {
      return '<span class="tag' + (t.indexOf('no timing rule') === 0 ? ' none' : '') + '">' + escapeHtml(t) + '</span>';
    }).join('') : '<span class="tag none">label not read yet</span>';
    var held = m.held_back || [];
    if (held.length) tags += '<button class="tag held" onclick="openHeldBack(' + m.id + ')" title="Rules the label didn’t support">' +
      held.length + (held.length === 1 ? ' rule' : ' rules') + ' held back</button>';
    return '<li class="med"><div class="med-info"><div><span class="med-name">' + escapeHtml(m.display_name) + '</span>' +
      (m.generic ? '<span class="med-generic">' + escapeHtml(m.generic) + '</span>' : '') + '</div>' +
      '<div class="med-line">' + medLine(m) + '</div><div class="tags">' + tags + '</div></div>' +
      '<button class="icon-btn danger" title="Remove" aria-label="Remove ' + escapeHtml(m.display_name) + '" ' +
      'onclick="removeMed(' + m.id + ')">' + icon('trash') + '</button></li>';
  }).join('');
}
function openHeldBack(medId) {
  var m = state.meds.filter(function(x) { return x.id === medId; })[0];
  openModal('<h2>Held back for ' + escapeHtml(m.display_name) + '</h2>' +
    '<p class="muted">Morpheus double-checks every rule against the label sentence it came from. ' +
    'These didn’t match what the label says, so Morpheus doesn’t use them. Ask your pharmacist if they matter for you.</p>' +
    m.held_back.map(function(h) {
      return '<div class="label-box"><div class="label-head">' + escapeHtml(h.text) + '</div>' + escapeHtml(h.reason) + '</div>';
    }).join('<div style="height:8px"></div>') +
    '<div class="modal-actions"><button class="btn btn-primary" onclick="closeModal()">OK</button></div>');
}
function openAddMed() {
  openModal('<h2>Add a medication</h2>' +
    '<p class="muted">Morpheus reads its FDA label and fits it into your day. Use the prescription’s times per day.</p>' +
    '<div id="modal-error" class="msg"></div>' +
    '<div class="form-grid">' +
    '<div class="suggest-wrap full"><label class="field">Medication <input type="text" id="med-name" placeholder="e.g. Synthroid or levothyroxine" autocomplete="off"></label>' +
    '<ul class="suggestions" id="suggestions"></ul></div>' +
    '<label class="field">Dose <input type="text" id="med-dose" placeholder="e.g. 50 mcg"></label>' +
    '<label class="field">How often <select id="med-freq" onchange="document.getElementById(\'weekday-field\').style.display = this.value === \'weekly\' ? \'\' : \'none\'">' +
    '<option value="1">Once a day</option><option value="2">2× a day</option><option value="3">3× a day</option>' +
    '<option value="4">4× a day</option><option value="weekly">Once a week</option></select></label>' +
    '<label class="field" id="weekday-field" style="display:none">On <select id="med-weekday">' +
    WEEKDAYS.map(function(d, i) { return '<option value="' + i + '">' + d + '</option>'; }).join('') + '</select></label>' +
    '<label class="field">Until (optional) <input type="date" id="med-until"></label></div>' +
    '<div class="modal-actions"><div class="working" id="working"><span class="spinner"></span>Reading the FDA label…</div>' +
    '<button class="btn btn-ghost" onclick="closeModal()">Cancel</button>' +
    '<button class="btn btn-primary" id="add-med" onclick="addMedication()">Add</button></div>', true);
  setupAutocomplete();
}
function addMedication() {
  var name = document.getElementById('med-name').value.trim();
  if (!name) { modalError('Type a medication name.'); return; }
  var freq = document.getElementById('med-freq').value;
  var btn = document.getElementById('add-med');
  btn.disabled = true;
  document.getElementById('working').classList.add('visible');
  postJson('/api/medications', {
    name: name, dose: document.getElementById('med-dose').value.trim(),
    frequency: freq === 'weekly' ? 'weekly' : 'daily', times_per_day: freq === 'weekly' ? 1 : +freq,
    weekday: document.getElementById('med-weekday').value, start_date: isoDate(new Date()),
    end_date: document.getElementById('med-until').value || null
  }).then(function(res) {
    if (!res.ok) { modalError(res.data.error); return; }
    closeModal();
    toast(res.data.warning || res.data.medication.display_name + ' added. Your schedule is updated.');
    loadAll();
  }).catch(function() { modalError('Something went wrong. Try again.'); })
    .finally(function() {
      btn.disabled = false;
      var w = document.getElementById('working'); if (w) w.classList.remove('visible');
    });
}
function removeMed(id) {
  var med = state.meds.find(function(m) { return m.id === id; });
  var name = med ? med.display_name : 'this medication';
  confirmModal('Remove ' + name + '?', 'It comes off your list and your schedule is re-planned without it. ' +
    'This doesn’t change your prescription. Check with your doctor before stopping any medication.', 'Remove', function() {
    api('/api/medications/' + id, { method: 'DELETE' }).then(function(res) {
      toast(res.ok ? name + ' removed.' : (res.data.error || 'Could not remove it.'));
      loadAll();
    });
  });
}

// ── medication-name autocomplete (inside the add window) ──

function setupAutocomplete() {
  var input = document.getElementById('med-name'), box = document.getElementById('suggestions');
  var timer = null, active = -1, names = [];
  function close() { box.className = 'suggestions'; active = -1; names = []; }
  function pick(i) { input.value = names[i]; close(); document.getElementById('med-dose').focus(); }
  function render() {
    if (!names.length) { close(); return; }
    box.innerHTML = names.map(function(n, i) {
      return '<li class="' + (i === active ? 'active' : '') + '" data-i="' + i + '">' + escapeHtml(n) + '</li>';
    }).join('');
    box.className = 'suggestions visible';
  }
  box.addEventListener('mousedown', function(e) { var li = e.target.closest('li'); if (li) { e.preventDefault(); pick(+li.dataset.i); } });
  input.addEventListener('input', function() {
    clearTimeout(timer);
    var q = input.value.trim();
    if (q.length < 2) { close(); return; }
    timer = setTimeout(function() {
      api('/api/drugs/suggest?q=' + encodeURIComponent(q)).then(function(res) {
        if (input.value.trim() !== q) return;
        names = res.data.names || []; active = -1; render();
      });
    }, 150);
  });
  input.addEventListener('keydown', function(e) {
    if (e.key === 'ArrowDown' && names.length) { e.preventDefault(); active = (active + 1) % names.length; render(); }
    else if (e.key === 'ArrowUp' && names.length) { e.preventDefault(); active = (active - 1 + names.length) % names.length; render(); }
    else if (e.key === 'Enter') { e.preventDefault(); if (active >= 0) pick(active); else addMedication(); }
    else if (e.key === 'Escape' && names.length) { e.stopPropagation(); close(); }
  });
  input.addEventListener('blur', function() { setTimeout(close, 100); });
}
