// ---------------------------------------------------------------------------
// Utilidades de UI
// ---------------------------------------------------------------------------

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(message, type = 'success') {
  const el   = document.getElementById('toastMsg');
  const text = document.getElementById('toastText');
  el.className = `toast align-items-center border-0 toast-${type}`;
  text.textContent = message;
  bootstrap.Toast.getOrCreateInstance(el, { delay: 3500 }).show();
}

function statusBadge(status) {
  const labels = {
    pending:   'Pendiente',
    sent:      'Enviado',
    reminded:  'Recordatorio',
    completed: 'Reseña ✓',
    opted_out: 'STOP',
    cancelled: 'Cancelado',
  };
  return `<span class="badge badge-${escapeHtml(status)}">${labels[status] || escapeHtml(status)}</span>`;
}

function formatTime(isoString) {
  if (!isoString) return '—';
  return new Date(isoString).toLocaleString('en-US', {
    timeZone: 'America/Chicago',
    month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit',
    hour12: true,
  });
}

async function withBtn(btn, loadingText, fn) {
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = loadingText;
  try {
    await fn();
  } catch {
    showToast('❌ Sin conexión. Intenta de nuevo.', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

// ---------------------------------------------------------------------------
// Wrapper fetch — redirige a login si la sesión expiró (401)
// ---------------------------------------------------------------------------

async function apiFetch(url, options = {}) {
  const res = await fetch(url, options);
  if (res.status === 401) {
    window.location.href = '/login';
    return null;
  }
  return res;
}

// ---------------------------------------------------------------------------
// Hora Texas en navbar
// ---------------------------------------------------------------------------

function updateTexasTime() {
  const now = new Date().toLocaleString('en-US', {
    timeZone: 'America/Chicago',
    weekday: 'short', hour: 'numeric', minute: '2-digit',
    hour12: true,
  });
  document.getElementById('texasTime').textContent = now + ' (TX)';
}

// ---------------------------------------------------------------------------
// Stats
// ---------------------------------------------------------------------------

async function loadStats() {
  try {
    const res  = await apiFetch('/api/v1/stats');
    if (!res) return;
    const data = (await res.json()).data;
    document.getElementById('statLeads').textContent =
      data.leads.total ?? '—';
    document.getElementById('statSent').textContent =
      (data.messages.by_status?.sent ?? 0) + (data.messages.by_status?.delivered ?? 0);
    document.getElementById('statReviews').textContent =
      data.jobs.by_status?.completed ?? 0;
  } catch {
    // stats opcionales — no bloquea el flujo
  }
}

// ---------------------------------------------------------------------------
// Jobs recientes
// ---------------------------------------------------------------------------

async function loadJobs() {
  const spinner = document.getElementById('jobsSpinner');
  const tbody   = document.getElementById('jobsBody');
  spinner.classList.remove('d-none');
  try {
    const [jobsRes, custRes] = await Promise.all([
      apiFetch('/api/v1/jobs?limit=10'),
      apiFetch('/api/v1/customers'),
    ]);
    if (!jobsRes || !custRes) return;
    const jobs      = (await jobsRes.json()).data;
    const customers = (await custRes.json()).data;

    const nameById = {};
    customers.forEach(c => { nameById[c.id] = c.name; });

    if (!jobs || jobs.length === 0) {
      tbody.innerHTML = '<tr><td colspan="4" class="text-center text-muted py-4">Sin trabajos aún</td></tr>';
      return;
    }

    tbody.innerHTML = jobs.map(job => `
      <tr>
        <td class="ps-3 fw-semibold">${escapeHtml(nameById[job.customer_id] || '—')}</td>
        <td>${escapeHtml(job.service)}</td>
        <td>${statusBadge(job.status)}</td>
        <td class="job-time">${formatTime(job.created_at)}</td>
        <td class="pe-3">${job.status === 'pending'
          ? `<button class="btn-cancel-job" onclick="cancelJob(${job.id})">Cancelar</button>`
          : ''
        }</td>
      </tr>
    `).join('');
  } catch {
    tbody.innerHTML = '<tr><td colspan="4" class="text-center text-danger py-4">Error cargando datos</td></tr>';
  } finally {
    spinner.classList.add('d-none');
  }
}

// ---------------------------------------------------------------------------
// Cancelar job pendiente
// ---------------------------------------------------------------------------

async function cancelJob(jobId) {
  if (!confirm('¿Cancelar el SMS programado para este trabajo?')) return;
  try {
    const res  = await apiFetch(`/api/v1/jobs/${jobId}`, {
      method:  'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ status: 'cancelled' }),
    });
    if (!res) return;
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('✅ SMS cancelado', 'success');
      loadJobs();
      loadActivity();
    } else {
      showToast('❌ Error: ' + (data.error || 'Intenta de nuevo'), 'error');
    }
  } catch {
    showToast('❌ Sin conexión. Intenta de nuevo.', 'error');
  }
}

// ---------------------------------------------------------------------------
// Formulario — registrar trabajo completado
// ---------------------------------------------------------------------------

document.getElementById('jobForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  await withBtn(document.getElementById('btnSend'), 'Enviando...', async () => {
    const res  = await apiFetch('/api/v1/jobs', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        phone:    document.getElementById('clientPhone').value.trim(),
        name:     document.getElementById('clientName').value.trim(),
        service:  document.getElementById('clientService').value.trim(),
        language: document.getElementById('clientLanguage').value,
        notes:    document.getElementById('clientNotes').value.trim() || null,
      }),
    });
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('✅ Solicitud programada — SMS en 45 minutos', 'success');
      document.getElementById('jobForm').reset();
      loadJobs();
      loadStats();
    } else {
      showToast('❌ Error: ' + (data.error || 'Intenta de nuevo'), 'error');
    }
  });
});

// ---------------------------------------------------------------------------
// Feed de actividad reciente
// ---------------------------------------------------------------------------

function timeAgo(isoString) {
  if (!isoString) return '';
  const utc  = isoString.endsWith('Z') ? isoString : isoString + 'Z';
  const diff = (Date.now() - new Date(utc)) / 1000;
  if (diff < 60)    return 'hace un momento';
  if (diff < 3600)  return Math.floor(diff / 60) + ' min';
  if (diff < 86400) return Math.floor(diff / 3600) + 'h';
  return Math.floor(diff / 86400) + 'd';
}

function activityLabel(e) {
  const map = {
    lead:                 `New lead: ${e.detail}`,
    job:                  `Job: ${e.detail}`,
    msg_lead_followup:    `Follow-up SMS → ${e.phone || ''}`,
    msg_review_request:   `Review request → ${e.phone || ''}`,
    msg_reminder:         `Reminder → ${e.phone || ''}`,
    msg_optout_confirm:   `Opt-out confirmed → ${e.phone || ''}`,
  };
  return map[e.type] || escapeHtml(e.detail || e.type);
}

function activityIcon(type) {
  const map = {
    lead:               '🔔',
    job:                '🔧',
    msg_lead_followup:  '📤',
    msg_review_request: '⭐',
    msg_reminder:       '🔁',
    msg_optout_confirm: '🚫',
  };
  return map[type] || '📋';
}

async function loadActivity() {
  const feed = document.getElementById('activityFeed');
  try {
    const res    = await apiFetch('/api/v1/activity');
    if (!res) return;
    const events = (await res.json()).data;

    if (!events || events.length === 0) {
      feed.innerHTML = '<div class="text-center text-muted py-4" style="font-size:0.85rem;">Sin actividad reciente</div>';
      return;
    }

    feed.innerHTML = events.map(e => `
      <div class="activity-item">
        <div class="activity-icon">${activityIcon(e.type)}</div>
        <div class="flex-grow-1">
          <div class="activity-detail">${escapeHtml(activityLabel(e))}</div>
          <div class="activity-time">${timeAgo(e.time)}</div>
        </div>
      </div>
    `).join('');
  } catch {
    feed.innerHTML = '<div class="text-center text-muted py-4" style="font-size:0.85rem;">Error cargando actividad</div>';
  }
}

// ---------------------------------------------------------------------------
// Importación masiva de contactos desde CSV
// ---------------------------------------------------------------------------

document.getElementById('importForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const file = document.getElementById('csvFile').files[0];
  if (!file) { showToast('Selecciona un archivo CSV primero', 'error'); return; }

  document.getElementById('importResults').classList.add('d-none');

  const formData = new FormData();
  formData.append('csv_file', file);
  formData.append('language', document.getElementById('importLanguage').value);
  formData.append('service',  document.getElementById('importService').value.trim());

  await withBtn(document.getElementById('btnImport'), 'Importando...', async () => {
    const res  = await apiFetch('/api/v1/leads/import', { method: 'POST', body: formData });
    if (!res) return;
    const json = await res.json();
    if (res.ok && json.success) {
      showImportResults(json.data);
      loadStats();
      document.getElementById('importForm').reset();
    } else {
      showToast('❌ ' + (json.error || 'Error importando'), 'error');
    }
  });
});

function showImportResults(d) {
  const el = document.getElementById('importResults');
  el.innerHTML = `
    <div class="row g-2 mb-2 text-center">
      <div class="col-3">
        <div class="import-stat-number text-success">${d.imported}</div>
        <div class="import-stat-label">Importados</div>
      </div>
      <div class="col-3">
        <div class="import-stat-number text-danger">${d.blacklisted}</div>
        <div class="import-stat-label">Blacklist</div>
      </div>
      <div class="col-3">
        <div class="import-stat-number text-warning">${d.duplicate}</div>
        <div class="import-stat-label">Duplicados</div>
      </div>
      <div class="col-3">
        <div class="import-stat-number text-secondary">${d.failed}</div>
        <div class="import-stat-label">Fallidos</div>
      </div>
    </div>
    ${d.imported > 0 ? `
      <div class="alert alert-success import-alert mb-0 mt-2">
        ✅ ${d.imported} contacto(s) en cola. El cron los enviará en los próximos 5 minutos.
      </div>` : ''}
    ${d.errors?.length > 0 ? `
      <div class="import-errors">
        <strong>Filas con problema:</strong>
        <ul class="mt-1">
          ${d.errors.map(e =>
            `<li>Fila ${e.row}: ${escapeHtml(e.reason)}${e.phone ? ' — ' + escapeHtml(e.phone) : ''}</li>`
          ).join('')}
        </ul>
      </div>` : ''}
  `;
  el.classList.remove('d-none');
}

// ---------------------------------------------------------------------------
// Blacklist
// ---------------------------------------------------------------------------

const _channelLabel = {
  sms:       'STOP SMS',
  whatsapp:  'STOP WhatsApp',
  phone:     '📞 Manual',
  web:       'Web',
};

async function loadBlacklist() {
  const body    = document.getElementById('blacklistBody');
  const spinner = document.getElementById('blacklistSpinner');
  spinner.classList.remove('d-none');
  try {
    const res     = await apiFetch('/api/v1/blacklist');
    if (!res) return;
    const entries = (await res.json()).data;

    if (!entries || entries.length === 0) {
      body.innerHTML = '<div class="text-center text-muted py-4" style="font-size:0.85rem;">Sin números bloqueados</div>';
      return;
    }

    body.innerHTML = `
      <table class="table jobs-table mb-0">
        <thead>
          <tr>
            <th class="ps-3">Teléfono</th>
            <th>Canal</th>
            <th>Fecha</th>
            <th class="pe-3">Acción</th>
          </tr>
        </thead>
        <tbody>
          ${entries.map(e => `
            <tr>
              <td class="ps-3 fw-semibold">${escapeHtml(e.phone)}</td>
              <td>${escapeHtml(_channelLabel[e.channel] || e.channel)}</td>
              <td class="job-time">${formatTime(e.opt_out_at)}</td>
              <td class="pe-3">
                <button class="btn-unblock" onclick="removeFromBlacklist('${e.phone}')">
                  Quitar
                </button>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch {
    body.innerHTML = '<div class="text-center text-danger py-4" style="font-size:0.85rem;">Error cargando blacklist</div>';
  } finally {
    spinner.classList.add('d-none');
  }
}

async function addToBlacklist() {
  const input = document.getElementById('blacklistPhone');
  const phone = input.value.trim();
  if (!phone) { showToast('Ingresa un número de teléfono', 'error'); return; }

  const btn     = document.getElementById('btnAddBlacklist');
  btn.disabled  = true;
  try {
    const res  = await apiFetch('/api/v1/blacklist', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ phone }),
    });
    if (!res) return;
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('🚫 Número bloqueado', 'success');
      input.value = '';
      loadBlacklist();
    } else {
      showToast('❌ ' + (data.error || 'Error'), 'error');
    }
  } catch {
    showToast('❌ Sin conexión. Intenta de nuevo.', 'error');
  } finally {
    btn.disabled = false;
  }
}

async function removeFromBlacklist(phone) {
  if (!confirm(`¿Quitar ${phone} de la blacklist?\n\nEsto permitirá enviarle SMS de nuevo.`)) return;
  try {
    const res  = await apiFetch(`/api/v1/blacklist/${encodeURIComponent(phone)}`, {
      method: 'DELETE',
    });
    if (!res) return;
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('✅ Número desbloqueado', 'success');
      loadBlacklist();
    } else {
      showToast('❌ ' + (data.error || 'Error'), 'error');
    }
  } catch {
    showToast('❌ Sin conexión. Intenta de nuevo.', 'error');
  }
}

// ---------------------------------------------------------------------------
// Indicador de estado del cron_worker
// ---------------------------------------------------------------------------

const CRON_CONFIG = {
  ok:      { cls: 'cron-ok',      text: '● SMS activo',   tip: 'Sistema funcionando correctamente' },
  warning: { cls: 'cron-warning', text: '● SMS demorado', tip: 'El sistema no ha corrido en más de 10 minutos' },
  error:   { cls: 'cron-error',   text: '● SMS inactivo', tip: 'El sistema no ha corrido en más de 30 minutos' },
  unknown: { cls: 'cron-unknown', text: '● SMS',          tip: 'Sin datos del sistema aún' },
};

async function loadCronStatus() {
  try {
    const res  = await fetch('/api/v1/health');
    const data = (await res.json()).data;
    const cron  = data.cron || {};
    const cfg   = CRON_CONFIG[cron.status] || CRON_CONFIG.unknown;
    const badge = document.getElementById('cronBadge');
    badge.className   = `cron-badge ${cfg.cls}`;
    badge.textContent = cfg.text;
    badge.title = cron.last_run
      ? `${cfg.tip}\nÚltima ejecución: ${cron.last_run} (hace ${cron.minutes_ago} min)`
      : cfg.tip;
  } catch {
    // silencioso — badge queda en último estado conocido
  }
}

// ---------------------------------------------------------------------------
// Arranque inicial + auto-refresh
// ---------------------------------------------------------------------------

updateTexasTime();
setInterval(updateTexasTime, 60000);

loadCronStatus();
loadStats();
loadJobs();
loadActivity();
loadBlacklist();

setInterval(() => { loadStats(); loadJobs(); loadActivity(); }, 30000);
setInterval(loadCronStatus, 120000);
