(function () {
  'use strict';

  const state = {
    token: localStorage.getItem('khai_hosp_token') || '',
    user: JSON.parse(localStorage.getItem('khai_hosp_user') || 'null'),
    meta: null,
    lang: localStorage.getItem('khai_hosp_lang') || 'en',
    selectedPatient: 'SGP01',
    patients: [],
    storeAudience: 'consumer',
    selectedStorePlan: null,
    toolkitMeta: null,
    toolkitCalculator: '',
    toolkitReferenceCategory: '',
    toolkitPlaybookCategory: '',
    toolkitEcgCategory: '',
    toolkitReferences: [],
    toolkitPlaybooks: [],
    toolkitRhythms: [],
    toolkitEcgDrill: null,
    toolkitView: 'calculators',
  };

  const TOOLKIT_CACHE_KEY = 'khai_toolkit_cache_v1';

  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    return String(value === undefined || value === null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[ch]));
  }

  function prettyLabel(value) {
    return escapeHtml(String(value || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()));
  }

  function showToast(msg) {
    const t = $('toast');
    t.textContent = msg;
    t.classList.remove('hidden');
    clearTimeout(showToast._tm);
    showToast._tm = setTimeout(() => t.classList.add('hidden'), 3200);
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    if (res.status === 401 && path !== '/api/auth/login') {
      doLogout();
      throw new Error('Session expired; please sign in.');
    }
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/pdf') || ct.includes('text/csv')) {
      if (!res.ok) throw new Error('Download failed');
      return res.blob();
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data.message || data.error || 'Request failed');
    return data;
  }

  async function apiUpload(path, formData) {
    const headers = {};
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    const res = await fetch(path, { method: 'POST', headers, body: formData });
    if (res.status === 401) { doLogout(); throw new Error('Session expired; please sign in.'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || data.error || 'Request failed');
    return data;
  }

  async function fetchStaffImageDataUrl(path) {
    const headers = {};
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    const res = await fetch(path, { headers });
    if (res.status === 401) { doLogout(); throw new Error('Session expired; please sign in.'); }
    if (!res.ok) throw new Error('Could not load photo');
    const blob = await res.blob();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error('Could not load photo'));
      reader.readAsDataURL(blob);
    });
  }

  function nutritionStrings() {
    const bundle = (state.meta && state.meta.i18n && (state.meta.i18n[state.lang] || state.meta.i18n.en)) || {};
    const s = bundle.strings || {};
    const t = (k, fb) => (s[k] != null && s[k] !== '') ? s[k] : fb;
    return t;
  }

  async function loadNutrition(code) {
    const el = $('nutrition-list');
    if (!el || !code) return;
    let data;
    try {
      data = await api(`/api/patients/${encodeURIComponent(code)}/nutrition/analyses?limit=20`);
    } catch (e) {
      el.innerHTML = `<p class="muted">${escapeHtml(e.message)}</p>`;
      return;
    }
    const t = nutritionStrings();
    const items = data.analyses || [];
    if (!items.length) {
      el.innerHTML = `<div class="item-box muted">${escapeHtml(t('ui_meal_photo_none', 'No meal photos yet.'))}</div>`;
      return;
    }
    const canReview = state.user && ['clinician', 'admin'].includes(state.user.role);
    el.innerHTML = '';
    items.forEach((item) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      const statusLabel = t('ui_status_' + String(item.status || '').toLowerCase().replace(/[^a-z0-9]+/g, '_'), String(item.status || '').replace(/_/g, ' '));
      box.innerHTML = `
        <div class="item-head"><strong>${escapeHtml(item.created_at || '')}</strong><span class="badge ${item.status === 'reviewed' ? 'ok' : 'medium'}">${escapeHtml(statusLabel)}</span></div>
        ${item.notes ? `<div class="small-txt mt-6">${escapeHtml(item.notes)}</div>` : ''}
        ${item.review_note ? `<div class="small-txt mt-6"><strong>${escapeHtml(t('ui_nutrition_review_note', 'Care team review'))}:</strong> ${escapeHtml(item.review_note)}</div>` : `<div class="small-txt muted mt-6">${escapeHtml(t('ui_nutrition_awaiting_review', 'Awaiting clinician/dietitian review'))}</div>`}
      `;
      const viewBtn = document.createElement('button');
      viewBtn.type = 'button';
      viewBtn.className = 'btn ghost small mt-6';
      viewBtn.textContent = t('ui_meal_photo_view', 'View photo');
      const img = document.createElement('img');
      img.className = 'nutrition-photo hidden';
      img.alt = t('ui_meal_photo_review', 'Meal photo (for review)');
      viewBtn.addEventListener('click', async () => {
        try {
          img.src = await fetchStaffImageDataUrl(`/api/nutrition/analyses/${encodeURIComponent(item.analysis_uid)}/image`);
          img.classList.remove('hidden');
        } catch (e) { showToast(e.message); }
      });
      box.appendChild(viewBtn);
      box.appendChild(img);
      if (canReview) {
        const form = document.createElement('form');
        form.className = 'row-form mt-8';
        form.innerHTML = `<input type="text" maxlength="1000" placeholder="${escapeHtml(t('ui_nutrition_add_review', 'Add review note'))}" required><button type="submit" class="btn primary small">${escapeHtml(t('ui_nutrition_save_review', 'Save review'))}</button>`;
        form.addEventListener('submit', async (ev) => {
          ev.preventDefault();
          const note = form.querySelector('input').value.trim();
          try {
            await api(`/api/nutrition/analyses/${encodeURIComponent(item.analysis_uid)}/review`, { method: 'POST', body: JSON.stringify({ note }) });
            showToast(t('ui_nutrition_save_review', 'Save review'));
            await loadNutrition(code);
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(form);
      }
      el.appendChild(box);
    });
  }

  function applyI18n() {
    if (!state.meta) return;
    const bundle = state.meta.i18n[state.lang] || state.meta.i18n.en;
    document.documentElement.lang = bundle.code || 'en';
    document.documentElement.dir = bundle.dir || 'ltr';
    const s = bundle.strings || {};
    const t = (k, fb) => (s[k] != null && s[k] !== '') ? s[k] : (fb != null ? fb : '');
    document.querySelectorAll('[data-i18n]').forEach((el) => {
      const key = el.getAttribute('data-i18n');
      if (!key) return;
      const v = t(key, el.textContent);
      if (v != null && v !== '') el.textContent = v;
    });
    document.querySelectorAll('[data-i18n-aria]').forEach((el) => {
      const key = el.getAttribute('data-i18n-aria');
      if (!key) return;
      const v = t(key, el.getAttribute('aria-label'));
      if (v != null && v !== '') el.setAttribute('aria-label', v);
    });
    if ($('ui-brand') && s.brand) $('ui-brand').textContent = s.brand;
    if ($('ui-tagline') && s.tagline) $('ui-tagline').textContent = s.tagline;
    const set = (id, key, fb) => { const el = $(id); if (el) el.textContent = t(key, fb != null ? fb : el.textContent); };
    set('nav-command', 'nav_command');
    set('nav-patients', 'nav_patients');
    set('nav-flow', 'nav_flow', 'Patient Flow');
    set('nav-meds', 'nav_meds');
    set('nav-mdt', 'nav_mdt');
    set('nav-toolkit', 'nav_toolkit', 'Bedside Toolkit');
    set('nav-stakeholders', 'nav_stakeholders', 'Stakeholders & MR Hub');
    set('nav-interop', 'nav_interop');
    set('nav-gov', 'nav_gov');
    set('nav-portal', 'nav_portal');
    set('nav-billing', 'nav_billing');
    set('btn-run-sweep', 'run_sweep');
    set('ui-safety-banner', 'safety_banner');
    set('ui-login-title', 'login_title');
    set('btn-logout', 'logout');
    set('btn-verify-audit', 'verify_audit');
    const badge = $('lang-review-badge');
    if (badge) {
      badge.textContent = bundle.reviewed ? t('lang_reviewed', 'Clinically Reviewed') : t('lang_draft', 'Draft Translation (Needs Native QA)');
      badge.className = bundle.reviewed ? 'badge ok' : 'badge medium';
    }
  }

  function renderRegionDetail(reg) {
    if (!reg) return;
    $('region-summary-line').textContent =
      `Active Profile: ${reg.name} (${reg.code}) · ${reg.fhir_profile} · ${reg.privacy_framework}`;
    $('region-detail-box').innerHTML = `
      <strong>${reg.name} (${reg.code}) — ${reg.fhir_profile}</strong><br>
      <span class="muted">Privacy:</span> ${reg.privacy_framework}<br>
      <span class="muted">Residency:</span> ${reg.data_residency}<br>
      <span class="muted">SaMD Authority:</span> ${reg.sa_md_authority}<br>
      <span class="muted">Identity:</span> ${reg.identity_system}<br>
      <span class="muted">Focus:</span> ${reg.closed_loop_focus}
    `;
  }

  async function loadMeta() {
    state.meta = await api('/api/meta');
    const regSel = $('region-select');
    regSel.innerHTML = '';
    state.meta.regions.forEach((r) => {
      const opt = document.createElement('option');
      opt.value = r.code;
      opt.textContent = `${r.code} — ${r.name}`;
      if (r.code === state.meta.active_region.code) opt.selected = true;
      regSel.appendChild(opt);
    });

    const langSel = $('lang-select');
    langSel.innerHTML = '';
    Object.values(state.meta.i18n).forEach((l) => {
      const opt = document.createElement('option');
      opt.value = l.code;
      opt.textContent = l.label + (l.reviewed ? '' : ' [Draft]');
      if (l.code === state.lang) opt.selected = true;
      langSel.appendChild(opt);
    });

    applyI18n();
    renderRegionDetail(state.meta.active_region);
  }

  function doLogout() {
    state.token = '';
    state.user = null;
    localStorage.removeItem('khai_hosp_token');
    localStorage.removeItem('khai_hosp_user');
    $('app-shell').classList.add('hidden');
    $('user-pill').classList.add('hidden');
    $('login-view').classList.remove('hidden');
  }

  async function enterApp() {
    $('login-view').classList.add('hidden');
    $('app-shell').classList.remove('hidden');
    $('user-pill').classList.remove('hidden');
    $('user-display').textContent = `${state.user.display_name} [${state.user.role}]`;
    await refreshAll();
  }

  async function refreshDashboard() {
    const data = await api('/api/dashboard');
    renderRegionDetail(data.active_region);
    const m = data.metrics;
    const kpis = [
      [m.patients_total, 'Active Patients'],
      [m.cohort_completeness_pct + '%', 'Cohort Completeness'],
      [m.open_tasks, 'Open Review Tasks'],
      [m.critical_tasks, 'Critical Tasks'],
      [m.open_med_discrepancies, 'Med Discrepancies'],
      [m.pending_diagnostic_studies, 'Studies Pending Sign-Off'],
      [m.open_mdt_cases, 'Open MDT Cases'],
      [m.clinician_override_rate_pct + '%', 'Clinician Override Rate'],
      [m.news2_high_risk_patients, 'NEWS2 High Risk'],
      [m.sepsis_screening_concerns, 'Sepsis Screen Flags'],
      [data.capacity.occupancy_pct + '%', 'Bed Occupancy'],
      [data.adherence.med_adherence_pct_7d + '%', 'Med Adherence (7d)'],
      [data.adherence.missed_doses_24h, 'Missed Doses (24h)'],
      [data.adherence.high_alert_missed_doses_24h, 'High-Alert Missed (24h)'],
    ];
    $('kpi-grid').innerHTML = kpis
      .map(([v, l]) => `<div class="kpi-card"><div class="kpi-val">${v}</div><div class="kpi-lbl">${l}</div></div>`)
      .join('');

    const tasksEl = $('tasks-list');
    tasksEl.innerHTML = data.tasks.length
      ? ''
      : '<p class="muted">No review tasks in queue.</p>';
    data.tasks.forEach((t) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.innerHTML = `
        <div class="item-head">
          <strong>[${t.code}] ${t.title}</strong>
          <span class="badge ${t.status === 'resolved' ? 'resolved' : t.priority}">${t.status === 'resolved' ? 'resolved' : t.priority}</span>
        </div>
        <div class="small-txt muted">Owner: ${t.owner_role} · SLA: ${t.sla_due_at}</div>
        <div class="small-txt">${t.detail}</div>
      `;
      if (t.status === 'open') {
        const btn = document.createElement('button');
        btn.className = 'btn ghost small';
        btn.classList.add('mt-6');
        btn.textContent = 'Mark Reviewed / Resolve';
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/tasks/${t.task_uid}/resolve`, {
              method: 'POST',
              body: JSON.stringify({ note: 'Reviewed in command center' }),
            });
            showToast('Task resolved');
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(btn);
      }
      tasksEl.appendChild(box);
    });

    const propsEl = $('proposals-list');
    propsEl.innerHTML = data.proposals.length ? '' : '<p class="muted">No agent proposals.</p>';
    data.proposals.forEach((p) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      const isDxDraft = (p.category || '') === 'diagnosis_support_draft';
      box.innerHTML = `
        <div class="item-head">
          <strong>[${p.code}] ${p.title}</strong>
          <span class="badge ${p.decision === 'pending' ? p.priority : p.decision}">${p.decision}</span>
        </div>
        <div class="small-txt muted">${p.agent_name} (${p.rule_version}) · ${escapeHtml(p.category || 'proposal')}${isDxDraft ? ' · decision support only' : ''}</div>
        <div class="small-txt muted">${p.confidence_note}</div>
        <div class="small-txt">${p.rationale}</div>
        ${isDxDraft ? '<div class="small-txt muted mt-6">Not a diagnosis. Clinician review/sign-off required before any action.</div>' : ''}
        <div class="small-txt muted">Evidence: <code>${escapeHtml(p.evidence_json || '')}</code></div>
        ${p.review_rationale ? `<div class="small-txt mt-6"><strong>Reviewed:</strong> ${escapeHtml(p.review_rationale)}${p.reviewer_qualification ? ' · ' + escapeHtml(p.reviewer_qualification) : ''}${p.review_basis ? ' · basis: ' + escapeHtml(p.review_basis) : ''}</div>` : ''}
      `;
      if (p.decision === 'pending') {
        const rationale = document.createElement('input');
        rationale.type = 'text';
        rationale.maxLength = 1000;
        rationale.className = 'mt-6';
        rationale.placeholder = 'Review rationale (required for auditable human decision)';
        rationale.setAttribute('aria-label', 'Review rationale');
        const basis = document.createElement('input');
        basis.type = 'text';
        basis.maxLength = 500;
        basis.className = 'mt-6';
        basis.placeholder = 'Review basis / cited source (optional)';
        basis.setAttribute('aria-label', 'Review basis');
        box.appendChild(rationale);
        box.appendChild(basis);
        const row = document.createElement('div');
        row.className = 'actions-row';
        row.classList.add('mt-6');
        ['accepted', 'edited', 'rejected'].forEach((dec) => {
          const b = document.createElement('button');
          b.className = dec === 'accepted' ? 'btn primary small' : 'btn ghost small';
          b.textContent = dec[0].toUpperCase() + dec.slice(1);
          b.addEventListener('click', async () => {
            const reviewRationale = rationale.value.trim();
            if (!reviewRationale) {
              showToast('Enter a review rationale before deciding');
              rationale.focus();
              return;
            }
            try {
              await api(`/api/proposals/${p.proposal_uid}/decision`, {
                method: 'POST',
                body: JSON.stringify({
                  decision: dec,
                  note: reviewRationale,
                  rationale: reviewRationale,
                  review_basis: basis.value.trim(),
                }),
              });
              showToast(`Proposal ${dec}`);
              await refreshDashboard();
              await refreshGovernanceEvidence();
            } catch (e) { showToast(e.message); }
          });
          row.appendChild(b);
        });
        box.appendChild(row);
      }
      propsEl.appendChild(box);
    });

    const hl7El = $('hl7-inbox-list');
    hl7El.innerHTML = data.hl7_inbox.map((h) => `
      <div class="item-box">
        <div class="item-head"><strong>${h.message_type} (${h.message_control_id})</strong><span class="badge ok">${h.status}</span></div>
        <div class="small-txt">${h.summary}</div>
      </div>
    `).join('') || '<p class="muted">No HL7 messages ingested yet.</p>';

    const pilot = await api('/api/pilot/metrics');
    const pk = pilot.kpis;
    const pt = pilot.pilot_targets;
    $('pilot-kpi-strip').innerHTML = `
      <strong>Completeness:</strong> ${pk.weekly_record_completeness_pct}% (target ≥${pt.completeness_target_pct}%) ·
      <strong>Median Review Time:</strong> ${pk.median_time_to_review_hours}h (SLA ≤${pt.median_review_sla_hours}h) ·
      <strong>Med Discrepancy Resolution:</strong> ${pk.medication_discrepancy_resolution_pct}% (${pk.medication_discrepancies_total} total, target ≥${pt.discrepancy_resolution_target_pct}%) ·
      <strong>Remote Follow-ups:</strong> ${pk.internet_hospital_followups_total} scheduled (${pk.internet_hospital_followups_completed} completed) ·
      <strong>Clinician Override Rate:</strong> ${pk.clinician_override_rate_pct}% (alert-fatigue limit &lt;${pt.override_rate_warning_threshold_pct}%)
    `;
    const rmod = await api('/api/ops/resource-model');
    const qParts = Object.entries(rmod.department_queues).map(
      ([role, q]) => `${role}: ${q.open_tasks} open (${q.status})`
    );
    $('resource-model-strip').innerHTML =
      `<strong>Department Queue Load:</strong> ${qParts.join(' · ')}<br><strong>Allocation Note:</strong> ${rmod.recommendations[0]}`;
  }

  async function loadPatientDetail(code) {
    state.selectedPatient = code;
    const d = await api(`/api/patients/${code}`);
    const p = d.patient;
    $('pd-title').textContent = `${p.code} — ${p.ward_or_clinic}`;
    $('pd-meta').textContent = `Region: ${p.region_code} · Age: ${p.age_band} · Risk: ${p.risk_tier} · Conditions: ${p.conditions_json}`;

    const obsRows = d.observations.slice(0, 10).map((o) =>
      `<tr><td>${o.observed_at.slice(0, 16)}</td><td>${o.display}</td><td>${o.value_text} ${o.unit}</td><td>${o.source}</td><td>${o.interpretation}</td></tr>`
    ).join('') || '<tr><td colspan="5">No observations</td></tr>';

    const consentStatus = d.consents[0] ? `${d.consents[0].status} (${d.consents[0].granted_at})` : 'none';
    const linkInfo = d.identity_links.map((l) => `${l.system_type}: ***${l.external_id_last4} (${l.active ? 'active' : 'revoked'})`).join(', ') || 'Pseudonymous only (no MRN linked)';

    const ew = d.early_warning;
    const ewsBadge = ew.risk_level === 'high' ? 'critical' : (ew.risk_level === 'medium' ? 'high' : (ew.risk_level === 'low_medium' ? 'medium' : 'ok'));
    const ewsRows = ew.components.map((c) => `<tr><td>${c.label}</td><td>${c.value}${c.unit ? ' ' + c.unit : ''}</td><td>+${c.points}</td></tr>`).join('') || '<tr><td colspan="3">No NEWS2 parameters measured yet</td></tr>';
    const missingTxt = ew.missing_parameters.length ? ew.missing_parameters.join(', ') : 'none';

    $('pd-content').innerHTML = `
      <div class="callout mb-12">
        <div class="item-head">
          <strong>NEWS2 Early Warning: ${ew.news2_score} — ${ew.risk_label}</strong>
          <span class="badge ${ewsBadge}">${ew.risk_level.replace('_', ' ')}</span>
        </div>
        <div class="small-txt muted mt-6">Sepsis screening: ${ew.sepsis.concern ? 'concern — red flags present' : 'no current concern'} · Missing parameters: ${missingTxt}</div>
        <table class="ews-table"><thead><tr><th>Parameter</th><th>Value</th><th>Points</th></tr></thead><tbody>${ewsRows}</tbody></table>
        <div class="actions-row mt-8">
          <button type="button" class="btn ghost small" id="btn-assess-ews">Run Early-Warning Assessment</button>
        </div>
      </div>
      <div class="callout mb-12">
        <strong>Consent:</strong> ${consentStatus} · <strong>Identity Links:</strong> ${linkInfo}
        <div class="actions-row mt-8">
          <button type="button" class="btn ghost small" id="btn-grant-consent">Record Consent</button>
          <button type="button" class="btn danger small" id="btn-revoke-consent">Revoke Consent &amp; Unlink MRN</button>
        </div>
        <form id="link-mrn-form" class="row-form mt-8 mb-0">
          <input type="text" id="mrn-sys" value="HIS_MRN" placeholder="System (HIS_MRN / ABHA / IHI)">
          <input type="text" id="mrn-val" placeholder="External ID (encrypted at rest)" required>
          <button type="submit" class="btn primary small">Link Consent-Gated ID</button>
        </form>
      </div>
      <h4>Recent Clinical &amp; Home Observations (LOINC / Measured)</h4>
      <table><thead><tr><th>Time</th><th>Observation</th><th>Value</th><th>Source</th><th>Flag</th></tr></thead><tbody>${obsRows}</tbody></table>
      <h4 class="mt-14">Home Day Logs (${d.days.length} days encrypted at rest)</h4>
      <div class="list-stack">
        ${d.days.slice(0, 5).map((day) => `<div class="item-box"><div class="item-head"><strong>${day.date}</strong><span class="badge ${day.completeness === 'complete' ? 'ok' : 'medium'}">${day.completeness}</span></div><div class="small-txt">Medicines: ${JSON.stringify(day.record.medicines || {})} · Note: ${day.record.note || '-'}</div></div>`).join('') || '<p class="muted">No synced day logs.</p>'}
      </div>
    `;

    $('btn-assess-ews').addEventListener('click', async () => {
      try {
        const r = await api(`/api/patients/${code}/early-warning/assess`, { method: 'POST', body: '{}' });
        showToast(`NEWS2 ${r.assessment.news2_score} · ${r.assessment.risk_level}; review task raised if elevated`);
        await loadPatientDetail(code);
        await refreshDashboard();
      } catch (e) { showToast(e.message); }
    });

    $('btn-grant-consent').addEventListener('click', async () => {
      try {
        await api(`/api/patients/${code}/consent`, { method: 'POST', body: JSON.stringify({ action: 'grant' }) });
        showToast('Consent recorded');
        await loadPatientDetail(code);
      } catch (e) { showToast(e.message); }
    });
    $('btn-revoke-consent').addEventListener('click', async () => {
      try {
        await api(`/api/patients/${code}/consent`, { method: 'POST', body: JSON.stringify({ action: 'revoke' }) });
        showToast('Consent revoked & MRN links deactivated');
        await loadPatientDetail(code);
      } catch (e) { showToast(e.message); }
    });
    $('link-mrn-form').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try {
        await api(`/api/patients/${code}/identity-link`, {
          method: 'POST',
          body: JSON.stringify({ system_type: $('mrn-sys').value, external_id: $('mrn-val').value }),
        });
        showToast('Consent-gated ID linked');
        await loadPatientDetail(code);
      } catch (e) { showToast(e.message); }
    });
    loadNutrition(code);
  }

  async function refreshPatients() {
    const data = await api('/api/patients');
    state.patients = data.patients || [];
    const el = $('patient-list');
    el.innerHTML = '';
    data.patients.forEach((p) => {
      const box = document.createElement('div');
      box.className = 'item-box clickable' + (p.code === state.selectedPatient ? ' selected' : '');
      box.innerHTML = `
        <div class="item-head"><strong>${p.code}</strong><span class="badge ${p.risk_tier}">${p.risk_tier}</span></div>
        <div class="small-txt muted">${p.ward_or_clinic}</div>
        <div class="small-txt">${p.logged_days} days · ${p.open_tasks} tasks · ${p.open_discrepancies} med flags</div>
      `;
      box.addEventListener('click', () => {
        state.selectedPatient = p.code;
        refreshPatients();
      });
      el.appendChild(box);
    });
    if (data.patients.length) await loadPatientDetail(state.selectedPatient);
  }

  async function refreshMeds() {
    refreshDrugRefMeta();
    loadReferenceCatalogMeta();
    const data = await api('/api/medications/workspace');
    const discEl = $('discrepancies-list');
    discEl.innerHTML = data.discrepancies.length ? '' : '<p class="muted">No discrepancies.</p>';
    data.discrepancies.forEach((d) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.innerHTML = `
        <div class="item-head">
          <strong>[${d.code}] ${d.medication_name} — ${d.discrepancy_type}</strong>
          <span class="badge ${d.status === 'resolved' ? 'resolved' : d.severity}">${d.status === 'resolved' ? 'resolved' : d.severity}</span>
        </div>
        <div class="small-txt">${d.detail}</div>
      `;
      if (d.status === 'open') {
        const row = document.createElement('div');
        row.className = 'row-form';
        row.classList.add('mt-6');
        const inp = document.createElement('input');
        inp.placeholder = 'Resolution note (e.g. Counselled patient & verified)';
        const btn = document.createElement('button');
        btn.className = 'btn primary small';
        btn.textContent = 'Resolve';
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/medications/discrepancies/${d.id}/resolve`, {
              method: 'POST',
              body: JSON.stringify({ note: inp.value || 'Verified by pharmacist/clinician' }),
            });
            showToast('Discrepancy resolved');
            await refreshMeds();
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        row.appendChild(inp);
        row.appendChild(btn);
        box.appendChild(row);
      }
      discEl.appendChild(box);
    });

    const dispByOrder = {};
    data.dispenses.forEach((dp) => { dispByOrder[dp.order_uid] = dp; });

    const odEl = $('orders-dispenses-list');
    odEl.innerHTML = '';
    data.orders.forEach((o) => {
      const dp = dispByOrder[o.order_uid];
      const box = document.createElement('div');
      box.className = 'item-box';
      const refBadge = (o.drug_id || o.rxnorm_or_code) ? `<span class="badge">Ref: ${escapeHtml(o.drug_system || 'code')}${(o.drug_code || o.rxnorm_or_code) ? ':'+escapeHtml(String(o.drug_code || o.rxnorm_or_code)) : ''}</span>` : '<span class="badge warn">Unlinked ref</span>';
      const status = (o.status || 'active');
      const statusBadge = status === 'draft' ? '<span class="badge warn">Draft (needs sign-off)</span>' : '<span class="badge ok">Signed/active</span>';
      box.innerHTML = `
        <div class="item-head"><strong>[${o.code}] ${escapeHtml(o.medication_name || '')} (${escapeHtml(o.dose || '')} ${escapeHtml(o.frequency || '')})</strong><span class="badge ok">${o.order_uid}</span></div>
        <div class="small-txt muted">Status: ${statusBadge} Prescriber: ${escapeHtml(o.prescriber || '')} ${refBadge} ? ${dp ? `Dispensed ${dp.dispense_uid} (${dp.qr_token}) ? Handover: ${dp.handover_confirmed ? 'Confirmed' : 'Pending'}` : 'Not yet dispensed'}</div>
        ${o.drug_id ? `<div class="small-txt muted">Drug reference: ${escapeHtml(String(o.drug_id))} (reference only)</div>` : ''}
        ${status === 'draft' ? '<div class="small-txt mt-6 muted">Decision support only: draft is not active. Clinician sign-off required before dispense/schedule.</div>' : ''}
      `;
      if (status === 'draft') {
        const b = document.createElement('button');
        b.className = 'btn primary small';
        b.classList.add('mt-6');
        b.textContent = 'Sign order (clinician review)';
        b.addEventListener('click', async () => {
          const note = window.prompt('Clinician sign-off note (required). Confirm you reviewed this draft:', '') || '';
          if (!note.trim()) { showToast('Sign-off note is required'); return; }
          try {
            const res = await api(`/api/medications/orders/${encodeURIComponent(o.order_uid)}/sign`, {
              method: 'POST',
              body: JSON.stringify({ note: note.trim() }),
            });
            showToast(res.message || 'Order signed');
            await refreshMeds();
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(b);
      } else if (!dp) {
        const b = document.createElement('button');
        b.className = 'btn primary small';
        b.classList.add('mt-6');
        b.textContent = 'Dispense + Generate QR';
        b.addEventListener('click', async () => {
          try {
            const res = await api('/api/medications/dispense', {
              method: 'POST',
              body: JSON.stringify({ order_uid: o.order_uid, quantity: '30 tablets' }),
            });
            showToast(`Dispensed (${res.qr_token})`);
            await refreshMeds();
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(b);
      } else if (!dp.handover_confirmed) {
        const b = document.createElement('button');
        b.className = 'btn primary small';
        b.classList.add('mt-6');
        b.textContent = 'Confirm QR Handover';
        b.addEventListener('click', async () => {
          try {
            await api(`/api/medications/handover/${dp.dispense_uid}`, { method: 'POST', body: '{}' });
            showToast('Handover confirmed');
            await refreshMeds();
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(b);
      }
      odEl.appendChild(box);
    });

    renderAdherence(data);
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  let adherenceOrders = [];
  let adherencePlans = {};

  function statusBadgeClass(status) {
    if (status === 'taken') return 'ok';
    if (status === 'missed') return 'critical';
    if (status === 'scheduled') return 'pending';
    if (status === 'skipped') return 'medium';
    return 'muted';
  }

  function renderAdherence(data) {
    const adherence = data.adherence || {};
    const metrics = adherence.metrics || {};
    const kpiEl = $('adherence-kpi-grid');
    if (kpiEl) {
      const kpis = [
        [`${metrics.adherence_pct != null ? metrics.adherence_pct : 0}%`, 'Doses taken (7d)'],
        [`${metrics.on_time_pct != null ? metrics.on_time_pct : 0}%`, 'Taken on time (7d)'],
        [`${metrics.food_timing_pct != null ? metrics.food_timing_pct : 0}%`, 'Food-timing adherence'],
        [metrics.missed_24h != null ? metrics.missed_24h : 0, 'Missed doses (24h)'],
        [metrics.high_alert_missed_24h != null ? metrics.high_alert_missed_24h : 0, 'High-alert missed (24h)'],
        [metrics.adherence_alerts_open != null ? metrics.adherence_alerts_open : 0, 'Open adherence reviews'],
      ];
      kpiEl.innerHTML = kpis
        .map(([v, l]) => `<div class="kpi-card"><div class="kpi-val">${esc(v)}</div><div class="kpi-lbl">${esc(l)}</div></div>`)
        .join('');
    }

    const doseEl = $('dose-list');
    if (doseEl) {
      const doses = adherence.doses || [];
      doseEl.innerHTML = doses.length ? '' : '<p class="muted">No scheduled doses in this window. Save an administration plan or run the schedule sweep.</p>';
      doses.forEach((d) => {
        const box = document.createElement('div');
        box.className = 'item-box' + (d.high_alert ? ' dose-high-alert' : '');
        const badge = d.overdue ? 'overdue' : d.status;
        box.innerHTML = `
          <div class="item-head">
            <strong>[${esc(d.code)}] ${esc(d.medication_name)} ${esc(d.dose)} ${d.route ? `· ${esc(d.route)}` : ''}</strong>
            <span class="badge ${d.overdue ? 'critical' : statusBadgeClass(d.status)}">${esc(badge)}</span>
          </div>
          <div class="small-txt">${esc(d.scheduled_local)} · ${esc(d.slot_label)} · ${esc(d.instruction)}</div>
          <div class="small-txt muted">Window: ${esc(d.window_local)}${d.timing ? ` · recorded ${esc(d.timing)}` : ''}${d.notes ? ` · ${esc(d.notes)}` : ''}</div>
        `;
        if (d.can_confirm) {
          const row = document.createElement('div');
          row.className = 'row-form mt-6';
          [['taken', 'Taken'], ['skipped', 'Skip'], ['held', 'Hold']].forEach(([action, label]) => {
            const b = document.createElement('button');
            b.className = action === 'taken' ? 'btn primary small' : 'btn ghost small';
            b.textContent = label;
            b.addEventListener('click', async () => {
              let notes = '';
              if (action !== 'taken') {
                notes = window.prompt(`Reason for marking this dose ${action}:`, '') || '';
                if (!notes.trim()) { showToast('A reason is required'); return; }
              }
              try {
                await api(`/api/medications/doses/${d.id}/record`, {
                  method: 'POST',
                  body: JSON.stringify({ action, notes, method: 'staff_recorded' }),
                });
                showToast(`Dose recorded as ${action}`);
                await refreshMeds();
                await refreshDashboard();
              } catch (e) { showToast(e.message); }
            });
            row.appendChild(b);
          });
          box.appendChild(row);
        }
        doseEl.appendChild(box);
      });
    }

    adherenceOrders = data.orders || [];
    adherencePlans = {};
    (adherence.plans || []).forEach((p) => { adherencePlans[p.order_uid] = p; });
    const select = $('plan-order');
    if (!select) return;
    const previous = select.value;
    select.innerHTML = adherenceOrders
      .map((o) => `<option value="${esc(o.order_uid)}">[${esc(o.code)}] ${esc(o.medication_name)} — ${esc(o.order_uid)}</option>`)
      .join('');
    const target = adherenceOrders.find((o) => o.order_uid === previous) || adherenceOrders[0];
    if (target) {
      select.value = target.order_uid;
      fillPlanForm(target.order_uid);
    } else {
      $('plan-status').textContent = 'No medication orders yet.';
    }
  }

  function fillPlanForm(orderUid) {
    const plan = adherencePlans[orderUid];
    const order = adherenceOrders.find((o) => o.order_uid === orderUid);
    $('plan-route').value = plan ? plan.route : 'oral';
    $('plan-food').value = plan ? plan.food_relation : 'unspecified';
    $('plan-frequency').value = plan ? plan.frequency_code : 'OD';
    $('plan-dose').value = plan ? (plan.dose_amount || '') : '';
    $('plan-unit').value = plan ? (plan.dose_unit || '') : '';
    $('plan-times').value = plan && plan.times ? plan.times.join(', ') : '';
    $('plan-duration').value = plan && plan.duration_days ? plan.duration_days : '';
    $('plan-supply').value = plan && plan.days_supply ? plan.days_supply : '';
    $('plan-high-alert').checked = plan ? !!plan.high_alert : false;
    $('plan-instruction').value = plan ? (plan.instruction_text || '') : '';
    const card = $('instruction-card');
    // A background refresh of the same order must not hide a card the user just opened.
    if (card && card.dataset.orderUid && card.dataset.orderUid !== orderUid) {
      card.classList.add('hidden');
      delete card.dataset.orderUid;
    }
    const status = $('plan-status');
    if (!status) return;
    if (!plan) {
      status.textContent = order
        ? `No administration plan for ${order.medication_name}. Complete route, food timing, dose, and times, then save.`
        : 'Select an order.';
    } else if (plan.needs_review) {
      status.textContent = `Needs pharmacist review: ${plan.review_note || 'instructions incomplete'}. No schedule is generated until completed.`;
    } else {
      status.textContent = `${plan.status} · ${plan.instruction}${plan.next_dose_local ? ` · next dose ${plan.next_dose_local} (${plan.next_dose_slot})` : ''}`;
    }
  }

  async function runAdherenceSweep() {
    try {
      const res = await api('/api/medications/adherence/sweep', { method: 'POST', body: '{}' });
      const s = res.sweep || {};
      showToast(`Schedule sweep: ${s.doses_marked_missed || 0} missed, ${s.high_alert_alerts || 0} high-alert, ${s.refill_alerts || 0} refill alerts`);
      await refreshMeds();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  }

  async function refreshMdt() {
    const data = await api('/api/mdt/workspace');
    const stEl = $('studies-list');
    stEl.innerHTML = '';
    data.studies.forEach((s) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.innerHTML = `
        <div class="item-head"><strong>[${s.code}] ${s.modality} — ${s.study_type}</strong><span class="badge ${s.status}">${s.status}</span></div>
        <div class="small-txt muted">${s.study_uid} · ${s.department} · Priority: ${s.priority}</div>
        <div class="small-txt">${s.clinician_report || s.ai_preread_json}</div>
      `;
      if (s.status !== 'signed_off') {
        const row = document.createElement('div');
        row.className = 'row-form';
        row.classList.add('mt-6');
        const inp = document.createElement('input');
        inp.placeholder = 'Specialist signed report...';
        const btn = document.createElement('button');
        btn.className = 'btn primary small';
        btn.textContent = 'Sign Off';
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/studies/${s.study_uid}/signoff`, {
              method: 'POST',
              body: JSON.stringify({ report: inp.value || 'Verified by specialist; correlated with clinical history.' }),
            });
            showToast('Study signed off');
            await refreshMdt();
            await refreshDashboard();
          } catch (e) { showToast(e.message); }
        });
        row.appendChild(inp);
        row.appendChild(btn);
        box.appendChild(row);
      }
      stEl.appendChild(box);
    });

    const mdtEl = $('mdt-list');
    mdtEl.innerHTML = data.mdt_cases.length ? '' : '<p class="muted">No MDT cases.</p>';
    data.mdt_cases.forEach((c) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.innerHTML = `
        <div class="item-head"><strong>${c.title}</strong><span class="badge ${c.status === 'decided' ? 'ok' : 'medium'}">${c.status}</span></div>
        <div class="small-txt muted">Departments: ${c.departments_json}</div>
        <div class="small-txt">${c.decision_note || c.summary_json}</div>
      `;
      if (c.status !== 'decided') {
        const row = document.createElement('div');
        row.className = 'row-form';
        row.classList.add('mt-6');
        const inp = document.createElement('input');
        inp.placeholder = 'MDT consensus plan...';
        const btn = document.createElement('button');
        btn.className = 'btn primary small';
        btn.textContent = 'Record MDT Decision';
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/mdt/${c.case_uid}/decide`, {
              method: 'POST',
              body: JSON.stringify({ decision_note: inp.value || 'MDT agreed: 3-month repeat low-dose CT + continue antihypertensive.' }),
            });
            showToast('MDT decision recorded');
            await refreshMdt();
          } catch (e) { showToast(e.message); }
        });
        row.appendChild(inp);
        row.appendChild(btn);
        box.appendChild(row);
      }
      mdtEl.appendChild(box);
    });
  }

  async function refreshFollowupsAndAudit() {
    const fu = await api('/api/followups');
    $('followups-list').innerHTML = fu.followups.map((f) => `
      <div class="item-box">
        <div class="item-head"><strong>[${f.code}] ${f.followup_type}</strong><span class="badge ok">${f.status}</span></div>
        <div class="small-txt muted">${f.channel} · Scheduled: ${f.scheduled_for} · Clinician: ${f.clinician}</div>
        <div class="small-txt">${f.summary}</div>
      </div>
    `).join('') || '<p class="muted">No follow-ups scheduled.</p>';

    if (['admin', 'coordinator', 'clinician'].includes(state.user.role)) {
      const au = await api('/api/audit');
      $('audit-list').innerHTML = au.audit.slice(0, 12).map((a) => `
        <div class="item-box">
          <div class="item-head"><strong>${a.action}</strong><span class="badge muted">${a.region_code}</span></div>
          <div class="small-txt muted">${a.at} · ${a.actor} (${a.role}) · hash ${a.entry_hash.slice(0, 14)}...</div>
        </div>
      `).join('');
    }
  }

  async function refreshBilling() {
    const reg = $('billing-region-select').value || (state.meta && state.meta.active_region.code) || 'SG';
    const annual = $('billing-cycle-select').value === 'annual';
    const data = await api(`/api/billing/workspace?region=${encodeURIComponent(reg)}&annual=${annual ? 1 : 0}`);
    const act = data.active;
    const u = act.usage;
    $('billing-ethical-note').textContent = data.ethical_policy;
    $('billing-active-summary').innerHTML = `
      <div class="item-head">
        <div>
          <strong>Current Active Plan: ${act.plan.name} (${act.plan.code})</strong>
          <div class="small-txt muted">Cycle: ${act.subscription.billing_cycle} · Region: ${act.subscription.region_code} · Status: ${act.subscription.status}</div>
        </div>
        <div class="actions-row">
          <span class="badge ok">Patients: ${u.patients_used} / ${u.patient_limit.toLocaleString()}</span>
          <span class="badge ok">Staff Seats: ${u.seats_used} / ${u.seat_limit.toLocaleString()}</span>
        </div>
      </div>
    `;

    const addonsSelected = Array.from(document.querySelectorAll('.addon-check:checked')).map((el) => el.value);
    const grid = $('billing-plans-grid');
    grid.innerHTML = '';
    data.plans.forEach((p) => {
      const isCurrent = p.code === act.plan.code;
      const card = document.createElement('div');
      card.className = 'plan-card' + (isCurrent ? ' current' : '');
      card.innerHTML = `
        <div>
          <div class="item-head"><strong>${p.name}</strong><span class="badge ${isCurrent ? 'ok' : 'muted'}">${isCurrent ? 'Active' : p.code}</span></div>
          <div class="plan-price mt-6">${p.pricing.formatted}</div>
          <div class="small-txt muted">${p.tagline}</div>
          <ul class="plan-features mt-8">${p.highlights.map((h) => `<li>${h}</li>`).join('')}</ul>
        </div>
      `;
      const btn = document.createElement('button');
      btn.className = isCurrent ? 'btn ghost small' : 'btn primary small';
      btn.textContent = isCurrent ? 'Re-issue / Update Add-ons' : `Switch to ${p.name}`;
      btn.addEventListener('click', async () => {
        try {
          const picked = Array.from(document.querySelectorAll('.addon-check:checked')).map((el) => el.value);
          const res = await api('/api/billing/subscribe', {
            method: 'POST',
            body: JSON.stringify({
              plan_code: p.code,
              billing_cycle: $('billing-cycle-select').value,
              region_code: $('billing-region-select').value,
              addons: picked,
            }),
          });
          showToast(`Plan active (${p.code}) · Invoice ${res.invoice_uid}`);
          await refreshBilling();
          await refreshFollowupsAndAudit();
        } catch (e) { showToast(e.message); }
      });
      card.appendChild(btn);
      grid.appendChild(card);
    });

    const addonsEl = $('billing-addons-list');
    addonsEl.innerHTML = '';
    data.addons.forEach((a) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      const checked = addonsSelected.includes(a.code) ? 'checked' : '';
      box.innerHTML = `
        <div class="item-head">
          <label class="label-row-inline">
            <input type="checkbox" class="addon-check" value="${a.code}" ${checked}>
            <strong>${a.name}</strong>
          </label>
          <span class="badge muted">${a.symbol}${a.local_amount.toLocaleString()} (${a.billing})</span>
        </div>
        <div class="small-txt muted">${a.detail}</div>
      `;
      addonsEl.appendChild(box);
    });

    const invEl = $('billing-invoices-list');
    invEl.innerHTML = '';
    if (!data.invoices.length) {
      invEl.innerHTML = '<p class="muted">No invoices issued yet. Switch or renew a plan to generate a B2B Purchase Order invoice.</p>';
      return;
    }
    data.invoices.forEach((inv) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.innerHTML = `
        <div class="item-head">
          <strong>${inv.invoice_uid} — ${inv.plan_code} (${inv.billing_cycle})</strong>
          <span class="badge ${inv.status === 'paid' || inv.status === 'settled' ? 'ok' : 'medium'}">${inv.status}</span>
        </div>
        <div class="small-txt">Total: <strong>${inv.currency} ${Number(inv.amount).toLocaleString()}</strong> · Issued ${inv.issued_at} by ${inv.issued_by}</div>
      `;
      if (inv.status === 'issued_po') {
        const b = document.createElement('button');
        b.className = 'btn primary small';
        b.classList.add('mt-6');
        b.textContent = 'Mark PO Paid';
        b.addEventListener('click', async () => {
          try {
            await api(`/api/billing/invoices/${inv.invoice_uid}/mark-paid`, { method: 'POST', body: '{}' });
            showToast(`Invoice ${inv.invoice_uid} marked paid`);
            await refreshBilling();
          } catch (e) { showToast(e.message); }
        });
        box.appendChild(b);
      }
      invEl.appendChild(box);
    });
  }

  function addBedAction(box, bed) {
    const canCoordinate = state.user && (state.user.role === 'admin' || state.user.role === 'coordinator');
    if (!canCoordinate) return;
    if (bed.status === 'occupied') {
      const b = document.createElement('button');
      b.className = 'btn ghost small';
      b.classList.add('mt-6');
      b.textContent = 'Discharge to Cleaning';
      b.addEventListener('click', async () => {
        try {
          await api(`/api/flow/beds/${bed.id}/discharge`, { method: 'POST', body: '{}' });
          showToast(`Bed ${bed.bed_label} discharged to cleaning`);
          await refreshFlow();
          await refreshDashboard();
        } catch (e) { showToast(e.message); }
      });
      box.appendChild(b);
    } else if (bed.status === 'cleaning' || bed.status === 'blocked') {
      const b = document.createElement('button');
      b.className = 'btn primary small';
      b.classList.add('mt-6');
      b.textContent = 'Mark Available';
      b.addEventListener('click', async () => {
        try {
          await api(`/api/flow/beds/${bed.id}/release`, { method: 'POST', body: '{}' });
          showToast(`Bed ${bed.bed_label} marked available`);
          await refreshFlow();
          await refreshDashboard();
        } catch (e) { showToast(e.message); }
      });
      box.appendChild(b);
    }
  }

  async function refreshFlow() {
    const data = await api('/api/flow/board');
    const m = data.metrics;
    $('flow-summary-line').textContent =
      `Occupancy ${m.occupancy_pct}% · ${m.totals.occupied}/${m.totals.staffed_beds} staffed beds · ` +
      `${m.totals.available} available · ${m.totals.cleaning} cleaning · ${m.totals.blocked} blocked · ` +
      `${m.ed_boarders.length} ED boarder(s), ${m.ed_boarders_over_limit.length} over ${m.ed_boarding_limit_hours}h`;

    const kpis = [
      [m.occupancy_pct + '%', 'Occupancy'],
      [m.totals.available, 'Available Beds'],
      [m.ed_boarders.length, 'ED Boarders'],
      [m.ed_boarders_over_limit.length, 'ED Boarding >4h'],
      [m.discharge_ready.length, 'Discharge Ready'],
      [m.totals.blocked, 'Blocked Beds'],
    ];
    $('flow-kpi-grid').innerHTML = kpis
      .map(([v, l]) => `<div class="kpi-card"><div class="kpi-val">${v}</div><div class="kpi-lbl">${l}</div></div>`)
      .join('');

    const bedSel = $('flow-bed-select');
    const assignable = data.beds.filter((b) => b.status === 'available' || b.status === 'cleaning');
    bedSel.innerHTML = '';
    if (assignable.length) {
      assignable.forEach((b) => {
        const opt = document.createElement('option');
        opt.value = String(b.id);
        opt.textContent = `${b.ward} / ${b.bed_label} (${b.status})`;
        bedSel.appendChild(opt);
      });
    } else {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = 'No assignable beds';
      bedSel.appendChild(opt);
    }

    const patSel = $('flow-patient-select');
    const previous = patSel.value;
    patSel.innerHTML = '';
    state.patients.forEach((p) => {
      const opt = document.createElement('option');
      opt.value = p.code;
      opt.textContent = `${p.code} — ${p.ward_or_clinic}`;
      patSel.appendChild(opt);
    });
    if (previous && state.patients.some((p) => p.code === previous)) patSel.value = previous;

    const board = $('flow-board');
    board.innerHTML = '';
    if (!data.beds.length) {
      board.innerHTML = '<p class="muted">No beds configured for this site yet.</p>';
      return;
    }
    const wards = {};
    data.beds.forEach((b) => { (wards[b.ward] = wards[b.ward] || []).push(b); });
    Object.keys(wards).forEach((ward) => {
      const group = document.createElement('section');
      group.className = 'ward-group';
      const head = document.createElement('h4');
      head.textContent = `${ward} — ${wards[ward].filter((b) => b.status === 'occupied').length}/${wards[ward].length} occupied`;
      group.appendChild(head);
      const grid = document.createElement('div');
      grid.className = 'bed-grid';
      wards[ward].forEach((bed) => {
        const card = document.createElement('div');
        card.className = `bed-card ${bed.status}`;
        const who = bed.patient_code
          ? `${bed.patient_code}${bed.patient_risk ? ' · ' + bed.patient_risk : ''}`
          : '—';
        const extra = [];
        if (bed.status === 'occupied') extra.push(`in bed ${bed.occupied_hours}h`);
        if (bed.expected_discharge) extra.push(`EDD ${bed.expected_discharge}`);
        if (bed.discharge_barrier) extra.push(bed.discharge_barrier);
        card.innerHTML = `
          <div class="item-head"><strong>${bed.bed_label}</strong><span class="badge ${bed.status}">${bed.status}</span></div>
          <div class="small-txt">Patient: ${who}</div>
          <div class="small-txt muted">${bed.bed_type}${extra.length ? ' · ' + extra.join(' · ') : ''}</div>
        `;
        addBedAction(card, bed);
        grid.appendChild(card);
      });
      group.appendChild(grid);
      board.appendChild(group);
    });
  }

  async function refreshSustainability() {
    const box = $('sustainability-box');
    if (!state.user || state.user.role !== 'admin') {
      box.textContent = 'Admin sign-in required to view storage, retention, and sync-lifecycle metrics.';
      return;
    }
    const data = await api('/api/admin/sustainability');
    const s = data.storage;
    const p = data.policy;
    const c = data.archive_candidates;
    const h = data.sync_health;
    box.innerHTML = `
      <div class="item-head">
        <strong>Database ${s.db_megabytes} MB</strong>
        <span class="badge ok">${s.journal_mode}</span>
      </div>
      <div class="small-txt mt-6">Retention: ${p.retention_days} days for records · ${p.hl7_retention_days} days for raw HL7 · audit log retained forever</div>
      <div class="small-txt">Archive candidates: ${c.observations} observations · ${c.day_records} day records · ${c.hl7_inbox} HL7 messages</div>
      <div class="small-txt">Offline sync: ${h.active_sync_devices} active device(s) · ${h.stale_sync_devices} stale · ${h.sync_coverage_pct}% patient coverage</div>
      <ul class="plan-features mt-6">${data.recommendations.map((r) => `<li>${r}</li>`).join('')}</ul>
    `;
  }

  async function refreshGovernanceEvidence() {
    const useBox = $('intended-use-box');
    const oversightBox = $('oversight-evidence-box');
    const committeeBox = $('committee-mvp-box');
    if (!useBox || !oversightBox) return;
    if (!state.user) {
      useBox.textContent = 'Sign in to view the versioned intended-use register.';
      oversightBox.textContent = 'Sign in to view recorded human-review evidence.';
      if (committeeBox) committeeBox.textContent = 'Sign in to view local committee governance workflow records.';
      return;
    }
    try {
      const [use, evidence] = await Promise.all([
        api('/api/governance/intended-use'),
        api('/api/governance/oversight-evidence'),
      ]);
      useBox.innerHTML = `
        <div class="item-head"><strong>Intended-use register v${escapeHtml(use.version)}</strong><span class="badge muted">${escapeHtml(use.status)}</span></div>
        <p class="small-txt muted mt-6 mb-0">${escapeHtml(use.notice)}</p>
        <div class="list-stack mt-8">${(use.functions || []).map((f) => `
          <div class="item-box">
            <div class="item-head"><strong>${escapeHtml(f.name)}</strong><span class="badge muted">${escapeHtml(f.function_id)}</span></div>
            <div class="small-txt"><strong>Intended:</strong> ${escapeHtml(f.intended_use)}</div>
            <div class="small-txt"><strong>Not intended:</strong> ${escapeHtml(f.not_intended_for)}</div>
            <div class="small-txt muted">Oversight: ${escapeHtml(f.human_oversight)}</div>
          </div>`).join('')}</div>`;
      const o = evidence.oversight || {};
      oversightBox.innerHTML = `
        <div class="item-head"><strong>Recorded human-review evidence</strong><span class="badge muted">${escapeHtml(evidence.intended_use_version)}</span></div>
        <div class="small-txt mt-6">Decisions recorded: ${escapeHtml(String(o.decisions_recorded || 0))} · with rationale: ${escapeHtml(String(o.decisions_with_rationale || 0))} · with review basis: ${escapeHtml(String(o.decisions_with_review_basis || 0))} · with reviewer qualification: ${escapeHtml(String(o.decisions_with_reviewer_qualification || 0))}</div>
        <div class="small-txt">Overrides (edited/rejected): ${escapeHtml(String(o.overrides_recorded || 0))} · with override reason: ${escapeHtml(String(o.overrides_with_reason || 0))} · distinct deciding accounts: ${escapeHtml(String(o.distinct_decided_by || 0))} · audit verification: ${escapeHtml(o.audit_verification || '')}</div>
        <p class="small-txt muted mb-0">${escapeHtml(evidence.limits || '')}</p>`;
    } catch (e) { useBox.textContent = e.message; oversightBox.textContent = e.message; }
    if (committeeBox) {
      try {
        const cs = await api('/api/governance/committee/summary');
        committeeBox.innerHTML = `
          <div class="item-head"><strong>Local committee governance workflow MVP</strong><span class="badge muted">${escapeHtml(cs.constitution_status || 'not_constituted')}</span></div>
          <div class="small-txt mt-6">Ratified charters: ${escapeHtml(String(cs.ratified_charters || 0))} · Active members: ${escapeHtml(String(cs.active_members || 0))} · Committees with attested independent member: ${escapeHtml(String(cs.committees_with_attested_independent_member || 0))} · Decisions: ${escapeHtml(String(cs.decisions_total || 0))} · Independent reviews: ${escapeHtml(String(cs.independent_reviews_total || 0))} · Right-to-refuse recorded: ${escapeHtml(String(cs.right_to_refuse_recorded || 0))}</div>
          <div class="small-txt">Local intended-use ratifications: ${escapeHtml(String(cs.intended_use_revisions_ratified || 0))} (drafts: ${escapeHtml(String(cs.intended_use_revisions_draft || 0))}) · Clinical actions executed: ${escapeHtml(String(cs.clinical_actions_executed || 0))}</div>
          <p class="small-txt muted mb-0">${escapeHtml(cs.notice || '')}</p>`;
      } catch (ce) { committeeBox.textContent = ce.message; }
    }
  }

  function portalStatusClass(status) {
    const map = {
      active: 'ok', taken: 'ok', reviewed: 'ok', resolved: 'ok', completed: 'ok',
      high: 'high', urgent: 'critical', emergency: 'high', declined: 'high',
      submitted: 'pending', acknowledged: 'medium', scheduled: 'medium',
    };
    return map[status] || 'muted';
  }

  function renderPortalOverview(data) {
    const tokens = $('portal-tokens-list');
    tokens.innerHTML = '';
    if (!data.tokens.length) {
      tokens.innerHTML = '<p class="muted small-txt">No portal access has been issued.</p>';
    }
    data.tokens.forEach((token) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      const revoke = token.status === 'active'
        ? `<button class="btn small" type="button" data-portal-revoke="${escapeHtml(token.token_uid)}">Revoke</button>`
        : '';
      box.innerHTML = `
        <div class="item-head">
          <strong>${escapeHtml(token.code)} — ${escapeHtml(token.label)}</strong>
          <span class="badge ${token.status === 'active' ? 'ok' : 'muted'}">${escapeHtml(token.status)}</span>
        </div>
        <div class="small-txt muted mt-6">Expires ${escapeHtml(token.expires_at)} · issued by ${escapeHtml(token.created_by)}</div>
        ${token.last_used_at ? `<div class="small-txt muted">Last used ${escapeHtml(token.last_used_at)}</div>` : ''}
        ${revoke ? `<div class="actions-row mt-8">${revoke}</div>` : ''}
      `;
      tokens.appendChild(box);
    });

    const checkins = $('portal-checkins-list');
    checkins.innerHTML = '';
    if (!data.checkins.length) {
      checkins.innerHTML = '<p class="muted small-txt">No patient check-ins yet.</p>';
    }
    data.checkins.forEach((item) => {
      const box = document.createElement('div');
      box.className = 'item-box' + (item.emergency ? ' dose-high-alert' : '');
      const symptoms = (item.symptoms || []).map(prettyLabel).join(', ') || 'Free-text only';
      const review = item.status === 'new'
        ? `<button class="btn primary small" type="button" data-checkin-review="${escapeHtml(item.checkin_uid)}">Close review</button>`
        : `<span class="small-txt muted">Reviewed ${escapeHtml(item.reviewed_at || '')}</span>`;
      box.innerHTML = `
        <div class="item-head">
          <strong>${escapeHtml(item.code)} · severity ${escapeHtml(item.severity)}/5</strong>
          <span class="badge ${portalStatusClass(item.urgency)}">${escapeHtml(item.urgency)}</span>
        </div>
        <div class="small-txt mt-6"><strong>Symptoms:</strong> ${symptoms}</div>
        ${item.notes ? `<div class="small-txt mt-6">${escapeHtml(item.notes)}</div>` : ''}
        <div class="small-txt muted mt-6">${escapeHtml(item.created_at)} · ${escapeHtml(item.status)}</div>
        ${item.response_text ? `<div class="small-txt mt-6">${escapeHtml(item.response_text)}</div>` : ''}
        <div class="actions-row mt-8">${review}</div>
      `;
      checkins.appendChild(box);
    });

    const requests = $('portal-requests-list');
    requests.innerHTML = '';
    if (!data.requests.length) {
      requests.innerHTML = '<p class="muted small-txt">No refill or appointment requests yet.</p>';
    }
    data.requests.forEach((item) => {
      const box = document.createElement('div');
      box.className = 'item-box';
      box.setAttribute('data-requested-for', item.requested_for || '');
      box.setAttribute('data-request-mode', item.mode || '');
      const title = item.request_type === 'refill'
        ? `Refill: ${escapeHtml(item.medication_name || 'medicine')}`
        : 'Appointment request';
      const open = ['submitted', 'acknowledged', 'scheduled'].includes(item.status);
      const controls = open ? `
        <div class="row-form mt-8">
          <select data-request-status aria-label="Decision for ${escapeHtml(item.request_uid)}">
            <option value="acknowledged">Acknowledge</option>
            <option value="scheduled">Scheduled</option>
            <option value="completed">Completed</option>
            <option value="declined">Declined</option>
          </select>
          <button class="btn small" type="button" data-request-resolve="${escapeHtml(item.request_uid)}">Record decision</button>
        </div>` : '';
      box.innerHTML = `
        <div class="item-head">
          <strong>${title}</strong>
          <span class="badge ${portalStatusClass(item.status)}">${escapeHtml(item.status)}</span>
        </div>
        <div class="small-txt muted mt-6">${escapeHtml(item.code)} · ${escapeHtml(item.created_at || '')}${item.mode ? ' · ' + prettyLabel(item.mode) : ''}</div>
        ${item.requested_for ? `<div class="small-txt mt-6"><strong>Requested for:</strong> ${escapeHtml(item.requested_for)} ${item.preferred_window ? '(' + escapeHtml(prettyLabel(item.preferred_window)) + ')' : ''}</div>` : ''}
        ${item.reason ? `<div class="small-txt mt-6">${escapeHtml(item.reason)}</div>` : ''}
        ${item.request_type === 'appointment' && open ? `<div class="small-txt mt-6 muted">Scheduling is staff-confirmed only. \"Scheduled\" records a confirmed follow-up; it is not auto-booked.</div>` : ''}
        ${item.resolution_note ? `<div class="small-txt mt-6"><strong>Decision note:</strong> ${escapeHtml(item.resolution_note)}</div>` : ''}
        ${controls}
      `;
      requests.appendChild(box);
    });
  }

  function populatePortalPatients() {
    const select = $('portal-invite-patient');
    if (!select) return;
    const current = select.value;
    select.innerHTML = '';
    (state.patients || []).forEach((patient) => {
      const option = document.createElement('option');
      option.value = patient.code;
      option.textContent = `${patient.code} — ${patient.ward_or_clinic || 'clinic'}`;
      select.appendChild(option);
    });
    if (current) select.value = current;
    else if (state.selectedPatient) select.value = state.selectedPatient;
  }

  async function refreshPortal() {
    if (!state.user) return;
    populatePortalPatients();
    const allowed = ['coordinator', 'clinician', 'pharmacist', 'admin'];
    if (!allowed.includes(state.user.role)) {
      const message = '<p class="muted small-txt">Staff sign-in with a clinical, coordinator, pharmacy or admin role is required to review portal work.</p>';
      ['portal-tokens-list', 'portal-checkins-list', 'portal-requests-list'].forEach((id) => {
        $(id).innerHTML = message;
      });
      return;
    }
    try {
      const data = await api('/api/patient-portal/overview');
      renderPortalOverview(data);
    } catch (error) {
      const message = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
      $('portal-tokens-list').innerHTML = message;
      $('portal-checkins-list').innerHTML = message;
      $('portal-requests-list').innerHTML = message;
    }
  }

  // ── Bedside clinical toolkit ───────────────────────────────────────────────

  function toolkitSeverityClass(severity) {
    const map = { low: 'ok', moderate: 'medium', high: 'high', critical: 'critical' };
    return map[severity] || 'muted';
  }

  function renderToolkitCalculatorOptions(calculators) {
    const select = $('toolkit-calculator');
    const previous = state.toolkitCalculator;
    const groups = {};
    calculators.forEach((calc) => {
      const label = calc.category_label || calc.category;
      if (!groups[label]) groups[label] = [];
      groups[label].push(calc);
    });
    select.innerHTML = Object.keys(groups).map((label) => {
      const options = groups[label].map((calc) =>
        `<option value="${escapeHtml(calc.code)}">${escapeHtml(calc.name)}</option>`).join('');
      return `<optgroup label="${escapeHtml(label)}">${options}</optgroup>`;
    }).join('');
    if (previous && calculators.some((calc) => calc.code === previous)) {
      select.value = previous;
    }
    renderToolkitForm();
  }

  function renderToolkitForm() {
    const meta = state.toolkitMeta;
    if (!meta) return;
    const code = $('toolkit-calculator').value;
    const spec = meta.calculators.find((calc) => calc.code === code);
    if (!spec) return;
    state.toolkitCalculator = code;
    $('toolkit-calculator-desc').textContent = `${spec.description} Reference: ${spec.reference}.`;
    const form = $('toolkit-form');
    form.innerHTML = spec.fields.map((field) => {
      const key = escapeHtml(field.key);
      if (field.type === 'bool') {
        return `<label class="label-row-inline">
          <input type="checkbox" data-toolkit-field="${key}">
          <span>${escapeHtml(field.label)}</span>
        </label>`;
      }
      if (field.type === 'select') {
        const options = field.options.map((option) =>
          `<option value="${escapeHtml(option.value)}">${escapeHtml(option.label)}</option>`).join('');
        return `<label><span>${escapeHtml(field.label)}</span>
          <select data-toolkit-field="${key}">${options}</select>
        </label>`;
      }
      const required = field.required === false ? '' : 'required';
      const stepValue = field.step !== undefined ? field.step : (field.integer ? 1 : 'any');
      const step = `step="${escapeHtml(stepValue)}"`;
      return `<label><span>${escapeHtml(field.label)}</span>
        <input type="number" data-toolkit-field="${key}" min="${escapeHtml(field.min)}" max="${escapeHtml(field.max)}" ${step} ${required} inputmode="decimal">
      </label>`;
    }).join('');
    $('toolkit-result').innerHTML = '<p class="muted small-txt">Enter the values and calculate. Results are decision support, not a prescription.</p>';
  }

  function collectToolkitInputs(spec) {
    const form = $('toolkit-form');
    const inputs = {};
    spec.fields.forEach((field) => {
      const el = form.querySelector(`[data-toolkit-field="${field.key}"]`);
      if (!el) return;
      if (field.type === 'bool') inputs[field.key] = el.checked;
      else inputs[field.key] = el.value;
    });
    return inputs;
  }

  function renderToolkitResult(data) {
    const details = (data.details || []).map((item) =>
      `<li><strong>${escapeHtml(item.label)}:</strong> ${escapeHtml(item.value)}</li>`).join('');
    const warnings = (data.warnings || []).map((warning) =>
      `<li>${escapeHtml(warning)}</li>`).join('');
    $('toolkit-result').innerHTML = `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(data.result_label)}: ${escapeHtml(data.value)} ${escapeHtml(data.unit)}</strong>
          <span class="badge ${toolkitSeverityClass(data.severity)}">${escapeHtml(data.severity)}</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(data.interpretation)}</p>
        ${details ? `<ul class="plan-features mt-8">${details}</ul>` : ''}
        ${warnings ? `<div class="small-txt mt-8"><strong>Cautions</strong><ul class="plan-features">${warnings}</ul></div>` : ''}
        <p class="small-txt muted mt-8">${escapeHtml(data.safety_notice)}</p>
      </div>
    `;
  }

  async function runToolkitCalculator() {
    const meta = state.toolkitMeta;
    if (!meta) return;
    const spec = meta.calculators.find((calc) => calc.code === $('toolkit-calculator').value);
    if (!spec) return;
    try {
      const data = await api(`/api/toolkit/calculators/${encodeURIComponent(spec.code)}`, {
        method: 'POST',
        body: JSON.stringify({ inputs: collectToolkitInputs(spec) }),
      });
      renderToolkitResult(data);
    } catch (error) {
      $('toolkit-result').innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
    }
  }

  function toolkitCacheRead() {
    try {
      const raw = localStorage.getItem(TOOLKIT_CACHE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (error) {
      return null;
    }
  }

  function toolkitCacheWrite(patch) {
    try {
      const current = toolkitCacheRead() || {};
      const next = Object.assign({}, current, patch);
      next.saved_at = new Date().toISOString();
      localStorage.setItem(TOOLKIT_CACHE_KEY, JSON.stringify(next));
      renderToolkitCacheStatus();
    } catch (error) {
      // Storage can be full or blocked; caching is best-effort only.
    }
  }

  function renderToolkitCacheStatus() {
    const el = $('toolkit-cache-status');
    if (!el) return;
    const cache = toolkitCacheRead();
    if (!cache || !cache.saved_at) {
      el.textContent = 'Offline reference copy not saved yet.';
      return;
    }
    let when = cache.saved_at;
    try {
      when = new Date(cache.saved_at).toLocaleString();
    } catch (error) {
      // Keep the raw timestamp if the locale format fails.
    }
    el.textContent = `Offline reference copy saved ${when}. Calculations, the daily case and ECG grading still need a connection.`;
  }

  function toolkitOfflineNote() {
    return '<p class="small-txt muted">Showing the offline reference copy. Local protocols always take priority, and calculations need a connection.</p>';
  }

  function toolkitFilterByCategory(items, category) {
    if (!category) return items;
    return items.filter((item) => item.category === category);
  }

  function setToolkitView(view) {
    state.toolkitView = view;
    ['calculators', 'playbooks', 'ecg', 'references', 'learning'].forEach((name) => {
      const el = $(`toolkit-view-${name}`);
      if (el) el.classList.toggle('hidden', name !== view);
    });
    document.querySelectorAll('[data-toolkit-view]').forEach((btn) => {
      btn.classList.toggle('primary', btn.getAttribute('data-toolkit-view') === view);
    });
    if (view === 'playbooks' && !state.toolkitPlaybooks.length) refreshToolkitPlaybooks();
    if (view === 'ecg') {
      if (!state.toolkitRhythms.length) refreshToolkitEcgRhythms();
      if (!state.toolkitEcgDrill) refreshToolkitEcgDrill();
    }
  }

  function renderToolkitLeaderboard(rows) {
    const box = $('toolkit-leaderboard-learning');
    if (!box) return;
    if (!rows || !rows.length) {
      box.innerHTML = '<p class="muted small-txt">No one has answered a case yet. Be the first.</p>';
      return;
    }
    box.innerHTML = rows.map((row, index) => `
      <div class="item-box">
        <div class="item-head">
          <strong>${index + 1}. ${escapeHtml(row.username)}</strong>
          <span class="badge ${row.current_streak > 0 ? 'ok' : 'muted'}">${escapeHtml(row.current_streak)}-day streak</span>
        </div>
        <div class="small-txt muted mt-6">Best ${escapeHtml(row.longest_streak)} days · ${escapeHtml(row.total_correct)}/${escapeHtml(row.total_answered)} correct</div>
      </div>
    `).join('');
  }

  function renderToolkitCase(data) {
    const box = $('toolkit-case-learning');
    if (!box) return;
    const answer = data.answer;
    const correct = answer && answer.correct;
    const streakBadge = $('toolkit-streak-learning');
    if (streakBadge) {
      streakBadge.textContent = data.streak ? `${data.streak}-day streak` : 'No streak yet';
      streakBadge.className = `badge ${data.streak ? 'ok' : 'muted'}`;
    }
    const options = data.case.options.map((option, index) => {
      if (!answer) {
        return `<button type="button" class="btn small" data-toolkit-answer="${index}">${escapeHtml(option)}</button>`;
      }
      const isCorrect = index === answer.correct_index;
      const isChosen = index === answer.selected_index;
      const badge = isCorrect
        ? '<span class="badge ok">Correct answer</span>'
        : isChosen ? '<span class="badge high">Your answer</span>' : '';
      return `<div class="item-box"><div class="item-head"><span>${escapeHtml(option)}</span>${badge}</div></div>`;
    }).join('');
    const result = answer ? `
      <div class="item-box">
        <div class="item-head">
          <strong>${correct ? 'Correct' : 'Review this one'}</strong>
          <span class="badge ${correct ? 'ok' : 'high'}">${escapeHtml(data.case.category)}</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(answer.explanation)}</p>
        <p class="small-txt muted mt-6"><strong>Takeaway:</strong> ${escapeHtml(answer.takeaway)}</p>
      </div>
    ` : '<p class="small-txt muted">Pick one option. You can answer once per day.</p>';
    box.innerHTML = `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(data.case.category)} · ${escapeHtml(data.date)}</strong>
          <span class="badge muted">${escapeHtml(data.total_correct)}/${escapeHtml(data.total_answered)} correct</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(data.case.stem)}</p>
        <p class="mt-6"><strong>${escapeHtml(data.case.question)}</strong></p>
      </div>
      <div class="list-stack mt-8">${options}</div>
      ${result}
      <p class="small-txt muted">${escapeHtml(data.notice)}</p>
    `;
    renderToolkitLeaderboard(data.leaderboard);
  }

  async function refreshToolkitCase() {
    try {
      const data = await api('/api/toolkit/case-of-day');
      renderToolkitCase(data);
    } catch (error) {
      const box = $('toolkit-case-learning');
      if (box) box.innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)} The daily case needs a connection.</p>`;
    }
  }

  function renderToolkitReferenceCards(cards, options = {}) {
    const box = $('toolkit-references');
    if (!box) return;
    if (!cards.length) {
      box.innerHTML = '<p class="muted small-txt">No reference cards in this category.</p>';
      return;
    }
    const note = options.offline ? toolkitOfflineNote() : '';
    box.innerHTML = note + cards.map((card) => `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(card.title)}</strong>
          <span class="badge muted">${escapeHtml(card.category)}</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(card.summary)}</p>
        <ul class="plan-features mt-6">${card.points.map((point) => `<li>${escapeHtml(point)}</li>`).join('')}</ul>
        <div class="small-txt mt-6"><strong>Cautions</strong>
          <ul class="plan-features">${card.cautions.map((caution) => `<li>${escapeHtml(caution)}</li>`).join('')}</ul>
        </div>
        <p class="small-txt muted mt-6">${escapeHtml(card.source_note)}</p>
      </div>
    `).join('');
  }

  function renderToolkitReferenceCategories(categories) {
    const box = $('toolkit-ref-categories');
    if (!box) return;
    const all = [{ code: '', label: 'All' }].concat(categories || []);
    box.innerHTML = all.map((category) => {
      const active = state.toolkitReferenceCategory === category.code ? ' primary' : '';
      return `<button type="button" class="btn small${active}" data-toolkit-ref-category="${escapeHtml(category.code)}">${escapeHtml(category.label)}</button>`;
    }).join('');
  }

  async function refreshToolkitReferences() {
    const box = $('toolkit-references');
    const category = state.toolkitReferenceCategory;
    const suffix = category ? `?category=${encodeURIComponent(category)}` : '';
    try {
      const data = await api(`/api/toolkit/references${suffix}`);
      if (!category) toolkitCacheWrite({ references: data.cards });
      renderToolkitReferenceCards(data.cards);
    } catch (error) {
      const cache = toolkitCacheRead();
      if (cache && cache.references && cache.references.length) {
        renderToolkitReferenceCards(toolkitFilterByCategory(cache.references, category), { offline: true });
        return;
      }
      if (box) box.innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
    }
  }

  function renderToolkitPlaybookCategories(categories) {
    const box = $('toolkit-playbook-categories');
    if (!box) return;
    const all = [{ code: '', label: 'All' }].concat(categories || []);
    box.innerHTML = all.map((category) => {
      const active = state.toolkitPlaybookCategory === category.code ? ' primary' : '';
      return `<button type="button" class="btn small${active}" data-toolkit-playbook-category="${escapeHtml(category.code)}">${escapeHtml(category.label)}</button>`;
    }).join('');
  }

  function renderToolkitPlaybooks(playbooks, options = {}) {
    const box = $('toolkit-playbooks');
    if (!box) return;
    if (!playbooks.length) {
      box.innerHTML = '<p class="muted small-txt">No playbooks in this category.</p>';
      return;
    }
    const note = options.offline ? toolkitOfflineNote() : '';
    box.innerHTML = note + playbooks.map((playbook) => `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(playbook.title)}</strong>
          <span class="badge ${playbook.time_critical ? 'high' : 'muted'}">${escapeHtml(playbook.category)}</span>
        </div>
        <p class="small-txt mt-6"><strong>Trigger:</strong> ${escapeHtml(playbook.trigger)}</p>
        <div class="small-txt mt-6"><strong>Immediate actions</strong>
          <ul class="plan-features">${playbook.immediate.map((step) => `<li>${escapeHtml(step)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Next steps</strong>
          <ul class="plan-features">${playbook.next_steps.map((step) => `<li>${escapeHtml(step)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Pitfalls</strong>
          <ul class="plan-features">${playbook.pitfalls.map((step) => `<li>${escapeHtml(step)}</li>`).join('')}</ul>
        </div>
        <p class="small-txt muted mt-6">${escapeHtml(playbook.source_note)}</p>
      </div>
    `).join('');
  }

  async function refreshToolkitPlaybooks() {
    const box = $('toolkit-playbooks');
    const category = state.toolkitPlaybookCategory;
    const suffix = category ? `?category=${encodeURIComponent(category)}` : '';
    try {
      const data = await api(`/api/toolkit/playbooks${suffix}`);
      if (!category) {
        state.toolkitPlaybooks = data.playbooks || [];
        toolkitCacheWrite({ playbooks: state.toolkitPlaybooks });
      }
      renderToolkitPlaybooks(data.playbooks || []);
    } catch (error) {
      const cache = toolkitCacheRead();
      if (cache && cache.playbooks && cache.playbooks.length) {
        renderToolkitPlaybooks(toolkitFilterByCategory(cache.playbooks, category), { offline: true });
        return;
      }
      if (box) box.innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
    }
  }

  function renderToolkitEcgCategories(categories) {
    const box = $('toolkit-ecg-categories');
    if (!box) return;
    const all = [{ code: '', label: 'All' }].concat(categories || []);
    box.innerHTML = all.map((category) => {
      const active = state.toolkitEcgCategory === category.code ? ' primary' : '';
      return `<button type="button" class="btn small${active}" data-toolkit-ecg-category="${escapeHtml(category.code)}">${escapeHtml(category.label)}</button>`;
    }).join('');
  }

  function renderToolkitEcgRhythms(rhythms, options = {}) {
    const box = $('toolkit-ecg-rhythms');
    if (!box) return;
    if (!rhythms.length) {
      box.innerHTML = '<p class="muted small-txt">No rhythms in this category.</p>';
      return;
    }
    const note = options.offline ? toolkitOfflineNote() : '';
    box.innerHTML = note + rhythms.map((rhythm) => `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(rhythm.name)}</strong>
          <span class="badge muted">${escapeHtml(rhythm.category)}</span>
        </div>
        <ul class="plan-features mt-6">
          <li><strong>Rate:</strong> ${escapeHtml(rhythm.rate)}</li>
          <li><strong>Rhythm:</strong> ${escapeHtml(rhythm.rhythm)}</li>
          <li><strong>P waves:</strong> ${escapeHtml(rhythm.p_waves)}</li>
          <li><strong>QRS:</strong> ${escapeHtml(rhythm.qrs)}</li>
          <li><strong>Axis:</strong> ${escapeHtml(rhythm.axis)}</li>
        </ul>
        <div class="small-txt mt-6"><strong>Recognition features</strong>
          <ul class="plan-features">${rhythm.features.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Common causes</strong>
          <ul class="plan-features">${rhythm.causes.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Actions</strong>
          <ul class="plan-features">${rhythm.actions.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Cautions</strong>
          <ul class="plan-features">${rhythm.cautions.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <p class="small-txt mt-6"><strong>Teaching point:</strong> ${escapeHtml(rhythm.teaching)}</p>
        <p class="small-txt muted mt-6">${escapeHtml(rhythm.source_note)}</p>
      </div>
    `).join('');
  }

  async function refreshToolkitEcgRhythms() {
    const box = $('toolkit-ecg-rhythms');
    const category = state.toolkitEcgCategory;
    const suffix = category ? `?category=${encodeURIComponent(category)}` : '';
    try {
      const data = await api(`/api/toolkit/ecg/rhythms${suffix}`);
      if (!category) {
        state.toolkitRhythms = data.rhythms || [];
        toolkitCacheWrite({ rhythms: state.toolkitRhythms });
      }
      renderToolkitEcgRhythms(data.rhythms || []);
    } catch (error) {
      const cache = toolkitCacheRead();
      if (cache && cache.rhythms && cache.rhythms.length) {
        renderToolkitEcgRhythms(toolkitFilterByCategory(cache.rhythms, category), { offline: true });
        return;
      }
      if (box) box.innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
    }
  }

  function renderToolkitEcgStats(stats) {
    const el = $('toolkit-ecg-stats');
    if (!el) return;
    if (!stats || !stats.attempts) {
      el.textContent = 'No attempts yet';
      el.className = 'badge muted';
      return;
    }
    el.textContent = `${stats.correct_attempts}/${stats.attempts} correct · ${stats.accuracy}%`;
    el.className = `badge ${stats.accuracy >= 70 ? 'ok' : 'medium'}`;
  }

  function renderToolkitEcgDrill(data) {
    const box = $('toolkit-ecg-drill');
    if (!box) return;
    renderToolkitEcgStats(data.stats);
    const options = data.options.map((option) =>
      `<button type="button" class="btn small" data-toolkit-ecg-answer="${escapeHtml(option.code)}">${escapeHtml(option.name)}</button>`).join('');
    box.innerHTML = `
      <div class="item-box">
        <div class="item-head">
          <strong>${escapeHtml(data.question)}</strong>
          <span class="badge muted">${escapeHtml(data.date)}</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(data.stem)}</p>
      </div>
      <div class="actions-row mt-8">${options}</div>
      <p class="small-txt muted mt-8">${escapeHtml(data.notice)}</p>
    `;
  }

  function renderToolkitEcgResult(result) {
    const box = $('toolkit-ecg-drill');
    if (!box) return;
    renderToolkitEcgStats({ attempts: result.attempts, correct_attempts: result.correct_attempts, accuracy: result.accuracy });
    box.innerHTML = `
      <div class="item-box">
        <div class="item-head">
          <strong>${result.correct ? 'Correct' : 'Review this one'}</strong>
          <span class="badge ${result.correct ? 'ok' : 'high'}">${escapeHtml(result.correct_name)}</span>
        </div>
        <p class="small-txt mt-6">${escapeHtml(result.explanation)}</p>
        <div class="small-txt mt-6"><strong>Features</strong>
          <ul class="plan-features">${result.features.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <div class="small-txt mt-6"><strong>Cautions</strong>
          <ul class="plan-features">${result.cautions.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
        </div>
        <p class="small-txt muted mt-6">${escapeHtml(result.source_note)}</p>
      </div>
      <p class="small-txt muted mt-8">Start a new drill to keep practising.</p>
    `;
  }

  async function refreshToolkitEcgDrill() {
    const box = $('toolkit-ecg-drill');
    try {
      const data = await api('/api/toolkit/ecg/drill');
      state.toolkitEcgDrill = data;
      renderToolkitEcgDrill(data);
    } catch (error) {
      state.toolkitEcgDrill = null;
      if (box) box.innerHTML = `<p class="muted small-txt">${escapeHtml(error.message)} The ECG drill needs a connection.</p>`;
    }
  }

  async function answerToolkitEcgDrill(selected) {
    const drill = state.toolkitEcgDrill;
    if (!drill) return;
    try {
      const data = await api('/api/toolkit/ecg/drill/answer', {
        method: 'POST',
        body: JSON.stringify({ drill_id: drill.drill_id, selected }),
      });
      state.toolkitEcgDrill = null;
      renderToolkitEcgResult(data);
    } catch (error) {
      showToast(error.message);
    }
  }

  async function refreshToolkit() {
    if (!state.user) return;
    renderToolkitCacheStatus();
    let meta = null;
    try {
      meta = await api('/api/toolkit/meta');
    } catch (error) {
      const cache = toolkitCacheRead();
      if (cache && cache.calculators && cache.calculators.length) {
        state.toolkitMeta = {
          calculators: cache.calculators,
          categories: cache.categories || [],
          playbook_categories: cache.playbook_categories || [],
          ecg_categories: cache.ecg_categories || [],
        };
        const safety = $('toolkit-safety');
        if (safety) safety.textContent = 'Offline reference copy. Calculations, the daily case and ECG grading need a connection. Local protocols always take priority.';
        renderToolkitCalculatorOptions(state.toolkitMeta.calculators);
        renderToolkitReferenceCategories(state.toolkitMeta.categories);
        renderToolkitPlaybookCategories(state.toolkitMeta.playbook_categories);
        renderToolkitEcgCategories(state.toolkitMeta.ecg_categories);
        if (cache.references) renderToolkitReferenceCards(cache.references, { offline: true });
        if (cache.playbooks) renderToolkitPlaybooks(cache.playbooks, { offline: true });
        if (cache.rhythms) renderToolkitEcgRhythms(cache.rhythms, { offline: true });
        const caseBox = $('toolkit-case-learning');
        if (caseBox) caseBox.innerHTML = '<p class="muted small-txt">The daily case needs a connection.</p>';
        const ecgBox = $('toolkit-ecg-drill');
        if (ecgBox) ecgBox.innerHTML = '<p class="muted small-txt">The ECG drill needs a connection.</p>';
        return;
      }
      const message = `<p class="muted small-txt">${escapeHtml(error.message)}</p>`;
      ['toolkit-result', 'toolkit-case-learning', 'toolkit-references', 'toolkit-playbooks', 'toolkit-ecg-rhythms'].forEach((id) => {
        const el = $(id);
        if (el) el.innerHTML = message;
      });
      return;
    }
    state.toolkitMeta = meta;
    $('toolkit-safety').textContent = `${meta.safety_notice} ${meta.learning_notice}`;
    renderToolkitCalculatorOptions(meta.calculators);
    renderToolkitReferenceCategories(meta.categories);
    renderToolkitPlaybookCategories(meta.playbook_categories);
    renderToolkitEcgCategories(meta.ecg_categories);
    toolkitCacheWrite({
      calculators: meta.calculators,
      categories: meta.categories,
      playbook_categories: meta.playbook_categories,
      ecg_categories: meta.ecg_categories,
    });
    await Promise.all([
      refreshToolkitCase(),
      refreshToolkitReferences(),
      refreshToolkitPlaybooks(),
      refreshToolkitEcgRhythms(),
    ]);
  }

  async function submitToolkitAnswer(index) {
    try {
      await api('/api/toolkit/case-of-day', {
        method: 'POST',
        body: JSON.stringify({ selected_index: index }),
      });
      await refreshToolkitCase();
    } catch (error) {
      showToast(error.message);
    }
  }

  async function refreshAll() {
    await refreshDashboard();
    await refreshPatients();
    await refreshFlow();
    await refreshMeds();
    await refreshMdt();
    await refreshToolkit();
    await refreshFollowupsAndAudit();
    await refreshSustainability();
    await refreshGovernanceEvidence();
    await refreshPortal();
    await refreshBilling();
  }

  // Event Wiring
  document.querySelectorAll('.role-pick').forEach((btn) => {
    btn.addEventListener('click', () => {
      $('login-user').value = btn.getAttribute('data-user');
    });
  });

  $('login-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    $('login-error').classList.add('hidden');
    try {
      const res = await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: $('login-user').value, password: $('login-pass').value }),
      });
      state.token = res.token;
      state.user = res.user;
      localStorage.setItem('khai_hosp_token', res.token);
      localStorage.setItem('khai_hosp_user', JSON.stringify(res.user));
      await enterApp();
    } catch (e) {
      $('login-error').textContent = e.message;
      $('login-error').classList.remove('hidden');
    }
  });

  $('btn-logout').addEventListener('click', doLogout);

  document.querySelectorAll('.tab').forEach((t) => {
    t.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((x) => x.classList.remove('active'));
      document.querySelectorAll('.tab-panel').forEach((x) => x.classList.remove('active'));
      t.classList.add('active');
      $('tab-' + t.getAttribute('data-tab')).classList.add('active');
      if (t.getAttribute('data-tab') === 'portal') refreshPortal();
      if (t.getAttribute('data-tab') === 'toolkit') refreshToolkit();
      if (t.getAttribute('data-tab') === 'stakeholders') refreshStakeholders();
      if (t.getAttribute('data-tab') === 'billing') { refreshBuyerReadiness(); refreshSalesLeads(); }
    });
  });

  $('lang-select').addEventListener('change', (ev) => {
    state.lang = ev.target.value;
    localStorage.setItem('khai_hosp_lang', state.lang);
    applyI18n();
  });

  $('region-select').addEventListener('change', async (ev) => {
    const code = ev.target.value;
    if (!state.token) {
      renderRegionDetail(state.meta.regions.find((r) => r.code === code));
      return;
    }
    try {
      const res = await api('/api/site/region', { method: 'POST', body: JSON.stringify({ region_code: code }) });
      state.meta.active_region = res.active_region;
      renderRegionDetail(res.active_region);
      showToast(`Hospital region switched to ${res.active_region.name}`);
    } catch (e) {
      ev.target.value = state.meta.active_region.code;
      showToast(e.message);
    }
  });

  $('btn-run-sweep').addEventListener('click', async () => {
    try {
      const res = await api('/api/agents/sweep', { method: 'POST', body: '{}' });
      showToast(`Sweep complete: ${res.sweep.patients_processed} patients checked`);
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('btn-refresh-dash').addEventListener('click', refreshAll);

  $('btn-flow-refresh').addEventListener('click', refreshFlow);

  $('btn-flow-escalate').addEventListener('click', async () => {
    try {
      const res = await api('/api/flow/escalate', { method: 'POST', body: '{}' });
      const c = res.capacity;
      showToast(`Capacity sweep: ${c.tasks_created} task(s), occupancy ${c.occupancy_pct}%`);
      await refreshFlow();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  $('flow-assign-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const bedId = $('flow-bed-select').value;
    const code = $('flow-patient-select').value;
    if (!bedId || !code) {
      showToast('Select an assignable bed and a patient');
      return;
    }
    try {
      await api(`/api/flow/beds/${bedId}/assign`, {
        method: 'POST',
        body: JSON.stringify({ code, expected_discharge: $('flow-discharge-date').value }),
      });
      showToast(`Bed assigned to ${code}`);
      $('flow-discharge-date').value = '';
      await refreshFlow();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  $('btn-sustain-refresh').addEventListener('click', async () => {
    try {
      await refreshSustainability();
      showToast('Sustainability snapshot refreshed');
    } catch (e) { showToast(e.message); }
  });

  $('btn-gov-refresh').addEventListener('click', async () => {
    await refreshGovernanceEvidence();
    showToast('Governance evidence refreshed');
  });

  $('btn-retention-preview').addEventListener('click', async () => {
    try {
      const res = await api('/api/admin/sustainability/retention', {
        method: 'POST',
        body: JSON.stringify({ dry_run: true }),
      });
      const c = res.retention.candidates;
      showToast(`Retention dry-run: ${c.observations} observations, ${c.day_records} day logs, ${c.hl7_inbox} HL7 messages`);
      await refreshSustainability();
    } catch (e) { showToast(e.message); }
  });

  $('new-patient-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      const code = $('np-code').value.trim().toUpperCase();
      await api('/api/patients', {
        method: 'POST',
        body: JSON.stringify({ code, age_band: $('np-age').value, ward_or_clinic: $('np-ward').value }),
      });
      state.selectedPatient = code;
      $('np-code').value = '';
      showToast(`Patient ${code} registered`);
      await refreshPatients();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  $('btn-download-pdf').addEventListener('click', async () => {
    try {
      const blob = await api(`/api/patients/${state.selectedPatient}/one-pager.pdf`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `khai-clinician-brief-${state.selectedPatient}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      showToast('1-Page Clinician PDF downloaded');
    } catch (e) { showToast(e.message); }
  });

  $('btn-export-fhir').addEventListener('click', async () => {
    try {
      const bundle = await api(`/fhir/Patient/${state.selectedPatient}/$everything`);
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `fhir-everything-${state.selectedPatient}.json`;
      a.click();
      URL.revokeObjectURL(url);
      showToast(`FHIR R4 Bundle exported (${bundle.total} resources)`);
    } catch (e) { showToast(e.message); }
  });

  let selectedDrugRef = null; // {drug_id, canonical_name, system, code}

  async function refreshDrugRefMeta() {
    try {
      const m = await api('/api/drugs/meta');
      const meta = $('drug-ref-meta');
      if (meta) {
        const batches = (m.recent_import_batches || []).length;
        meta.textContent = `Drug reference records: ${m.drug_master_count || 0} (import batches: ${batches}). Reference only; clinician review required.`;
      }
    } catch (_) { /* non-critical */ }
  }

  async function runDrugRefSearch() {
    const q = ($('drug-ref-q') ? $('drug-ref-q').value : '').trim();
    const box = $('drug-ref-results');
    if (!box) return;
    if (q.length < 2) { box.innerHTML = '<div class="small-txt muted">Type at least 2 characters to search.</div>'; return; }
    try {
      const res = await api(`/api/drugs/search?q=${encodeURIComponent(q)}&limit=25`);
      const rows = res.results || [];
      if (!rows.length) { box.innerHTML = '<div class="small-txt muted">No matches in imported reference data.</div>'; return; }
      box.innerHTML = rows.map((r) => {
        const flags = (r.formulary_flags || []).map((f) => `${escapeHtml(f.list_name)} ${escapeHtml(f.list_version || '')}${f.section ? ' §'+escapeHtml(f.section) : ''}`).join(' · ');
        const names = (r.names || []).slice(0, 6).map((n) => escapeHtml(n.name)).join(', ');
        return `<div class="item-box">
          <strong>${escapeHtml(r.canonical_name)}</strong>
          <div class="small-txt muted">${flags || 'Imported reference entry'}</div>
          ${names ? `<div class="small-txt muted">Names: ${names}</div>` : ''}
          <button type="button" class="btn ghost small" data-drug-id="${escapeHtml(r.drug_id || '')}" data-drug-name="${escapeHtml(r.canonical_name)}">Use name</button>
        </div>`;
      }).join('');
      box.querySelectorAll('[data-drug-name]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const name = btn.getAttribute('data-drug-name') || '';
          const drugId = btn.getAttribute('data-drug-id') || '';
          const med = $('mo-med');
          if (med) med.value = name;
          selectedDrugRef = drugId ? { drug_id: drugId, drug_system: 'drug_reference', drug_code: drugId, canonical_name: name } : null;
          const meta = $('drug-ref-meta');
          if (meta && selectedDrugRef) meta.textContent = `Selected reference: ${name} (${drugId}). Review before signing.`;
          showToast('Drug name copied to medication field (review before signing).');
        });
      });
    } catch (e) {
      box.innerHTML = `<div class="small-txt error-text">${escapeHtml(e.message || String(e))}</div>`;
    }
  }

  const drugRefBtn = $('btn-drug-ref-search');
  if (drugRefBtn) drugRefBtn.addEventListener('click', runDrugRefSearch);
  const drugRefQ = $('drug-ref-q');
  if (drugRefQ) drugRefQ.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); runDrugRefSearch(); } });

  async function loadReferenceCatalogMeta() {
    try {
      const m = await api('/api/reference/catalog/meta');
      const meta = $('catalog-ref-meta');
      const srcSel = $('catalog-ref-source');
      const srcBox = $('catalog-ref-sources');
      if (srcSel) {
        const keep = srcSel.value;
        srcSel.innerHTML = '<option value="">All sources</option>' + (m.sources || []).map((s) => `<option value="${escapeHtml(s.source_id)}">${escapeHtml(s.source_name)}</option>`).join('');
        if (keep) srcSel.value = keep;
      }
      if (meta) meta.textContent = `Catalog sources: ${m.source_count || 0}, items: ${m.item_count || 0}. Metadata/links only; verify license/rights before reuse.`;
      if (srcBox) {
        srcBox.innerHTML = (m.sources || []).map((s) => `<div class="item-box">
          <strong>${escapeHtml(s.source_name)}</strong> <span class="badge">${escapeHtml(s.source_type || 'reference')}</span>
          <div class="small-txt muted">${escapeHtml(s.description || '')}</div>
          <div class="small-txt muted">Coverage: ${escapeHtml(s.coverage_notes || '')}</div>
          <div class="small-txt muted">License: ${escapeHtml(s.license_note || '')}</div>
          <div class="small-txt muted">Access: ${escapeHtml(s.access_note || '')}</div>
          ${s.source_url ? `<a class="small-txt" href="${escapeHtml(s.source_url)}" target="_blank" rel="noopener noreferrer">Open source</a>` : ''}
        </div>`).join('');
      }
    } catch (e) {
      const meta = $('catalog-ref-meta');
      if (meta) meta.textContent = `Reference catalog unavailable: ${e.message || e}`;
    }
  }

  async function runReferenceCatalogSearch() {
    const q = ($('catalog-ref-q') ? $('catalog-ref-q').value : '').trim();
    const sourceId = ($('catalog-ref-source') ? $('catalog-ref-source').value : '').trim();
    const box = $('catalog-ref-results');
    if (!box) return;
    try {
      const res = await api(`/api/reference/catalog?q=${encodeURIComponent(q)}&source_id=${encodeURIComponent(sourceId)}&limit=50`);
      const rows = res.results || [];
      if (!rows.length) { box.innerHTML = '<div class="small-txt muted">No matching catalog entries.</div>'; return; }
      box.innerHTML = rows.map((r) => `<div class="item-box">
        <div class="item-head"><strong>${escapeHtml(r.name || '')}</strong><span class="badge">${escapeHtml(r.item_type || 'item')}</span></div>
        <div class="small-txt muted">Source: ${escapeHtml(r.source_name || '')}${r.category ? ' · '+escapeHtml(r.category) : ''}${r.specimen_type ? ' · specimen: '+escapeHtml(r.specimen_type) : ''}${r.clinical_branch ? ' · '+escapeHtml(r.clinical_branch) : ''}</div>
        ${r.code_value ? `<div class="small-txt muted">Code: ${escapeHtml(r.code_system || 'code')}:${escapeHtml(r.code_value)}</div>` : ''}
        ${r.description ? `<div class="small-txt muted">${escapeHtml(r.description)}</div>` : ''}
        ${r.source_url ? `<a class="small-txt" href="${escapeHtml(r.source_url)}" target="_blank" rel="noopener noreferrer">Source link</a>` : ''}
      </div>`).join('');
    } catch (e) {
      box.innerHTML = `<div class="small-txt error-text">${escapeHtml(e.message || String(e))}</div>`;
    }
  }

  const catalogBtn = $('btn-catalog-ref-search');
  if (catalogBtn) catalogBtn.addEventListener('click', runReferenceCatalogSearch);
  const catalogQ = $('catalog-ref-q');
  if (catalogQ) catalogQ.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); runReferenceCatalogSearch(); } });
  const catalogMetaBtn = $('btn-catalog-ref-meta');
  if (catalogMetaBtn) catalogMetaBtn.addEventListener('click', loadReferenceCatalogMeta);


  $('new-order-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      const payload = {
        code: $('mo-code').value,
        medication_name: $('mo-med').value,
        dose: $('mo-dose').value,
        frequency: $('mo-freq').value,
      };
      if (selectedDrugRef && selectedDrugRef.drug_id) {
        payload.drug_id = selectedDrugRef.drug_id;
        payload.drug_system = selectedDrugRef.drug_system || 'drug_reference';
        payload.drug_code = selectedDrugRef.drug_code || selectedDrugRef.drug_id;
      }
      const res = await api('/api/medications/orders', { method: 'POST', body: JSON.stringify(payload) });
      $('mo-med').value = '';
      $('mo-dose').value = '';
      selectedDrugRef = null;
      showToast((res && res.message) || 'Draft medication order saved (clinician sign-off required)');
      await refreshMeds();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  $('plan-order').addEventListener('change', (ev) => fillPlanForm(ev.target.value));

  $('plan-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const orderUid = $('plan-order').value;
    if (!orderUid) { showToast('Select an order first'); return; }
    const times = $('plan-times').value.split(/[,;\s]+/).filter((t) => /^\d{1,2}:\d{2}$/.test(t));
    const body = {
      route: $('plan-route').value,
      food_relation: $('plan-food').value,
      dose_amount: $('plan-dose').value,
      dose_unit: $('plan-unit').value,
      frequency: $('plan-frequency').value,
      times,
      high_alert: $('plan-high-alert').checked,
      instruction_text: $('plan-instruction').value,
    };
    if ($('plan-duration').value) body.duration_days = Number($('plan-duration').value);
    if ($('plan-supply').value) body.days_supply = Number($('plan-supply').value);
    try {
      const res = await api(`/api/medications/orders/${orderUid}/plan`, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      showToast(res.plan && res.plan.needs_review ? 'Plan saved — pharmacist review required' : 'Administration plan saved & doses scheduled');
      await refreshMeds();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  $('btn-plan-pause').addEventListener('click', async () => {
    const orderUid = $('plan-order').value;
    if (!orderUid) { showToast('Select an order first'); return; }
    const reason = window.prompt('Reason for pausing this administration plan:', '') || '';
    if (!reason.trim()) { showToast('A pause reason is required'); return; }
    try {
      await api(`/api/medications/orders/${orderUid}/pause`, { method: 'POST', body: JSON.stringify({ reason }) });
      showToast('Plan paused; future doses held');
      await refreshMeds();
    } catch (e) { showToast(e.message); }
  });

  $('btn-plan-resume').addEventListener('click', async () => {
    const orderUid = $('plan-order').value;
    if (!orderUid) { showToast('Select an order first'); return; }
    try {
      await api(`/api/medications/orders/${orderUid}/resume`, { method: 'POST', body: '{}' });
      showToast('Plan resumed; schedule regenerated');
      await refreshMeds();
    } catch (e) { showToast(e.message); }
  });

  $('btn-plan-card').addEventListener('click', async () => {
    const orderUid = $('plan-order').value;
    if (!orderUid) { showToast('Select an order first'); return; }
    try {
      const res = await api(`/api/medications/orders/${orderUid}/instruction-card`);
      const card = res.card;
      const next = (card.next_doses || []).map((d) => `${esc(d.local)} (${esc(d.slot)})`).join(', ') || 'No future doses';
      const el = $('instruction-card');
      el.innerHTML = `
        <div class="item-head"><strong>${esc(card.medication_name)}</strong><span class="badge ${card.high_alert ? 'critical' : 'ok'}">${card.high_alert ? 'High alert' : 'Standard'}</span></div>
        <div class="mt-6"><strong>${esc(card.instruction)}</strong></div>
        <div class="small-txt mt-6">${esc(card.read_aloud)}</div>
        <div class="small-txt muted mt-6">Next doses: ${next}</div>
        <div class="small-txt muted mt-6">${esc(card.safety_note)}</div>
      `;
      el.dataset.orderUid = orderUid;
      el.classList.remove('hidden');
    } catch (e) { showToast(e.message); }
  });

  $('btn-adherence-sweep').addEventListener('click', runAdherenceSweep);
  $('btn-adherence-refresh').addEventListener('click', async () => {
    try {
      await refreshMeds();
      showToast('Dose schedule refreshed');
    } catch (e) { showToast(e.message); }
  });

  $('new-study-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/studies', {
        method: 'POST',
        body: JSON.stringify({ code: $('st-code').value, modality: $('st-mod').value, study_type: $('st-type').value }),
      });
      $('st-type').value = '';
      showToast('Diagnostic study queued for AI pre-read & MDT');
      await refreshMdt();
      await refreshDashboard();
    } catch (e) { showToast(e.message); }
  });

  const SAMPLE_HL7 = [
    'MSH|^~\\&|LEGACY_PACS_HIS|SHANGHAI_WARD|KHAI_OS|CENTRAL|202612051200||ORU^R01|MSG9001|P|2.5',
    'PID|1||MRN9001^^^HIS||ANON^PATIENT||19640101|M',
    'PV1|1|I|CARDIAC^04^12',
    'OBR|1|ORD55|RAD55|CT^Chest CT Angiography|||202612051130',
    'OBX|1|NM|8480-6^Systolic blood pressure||188|mm[Hg]|90-140|HH|||F|||202612051145',
    'OBX|2|NM|2823-3^Potassium [Moles/volume] in Serum||6.1|mmol/L|3.5-5.1|HH|||F|||202612051145',
  ].join('\n');

  const SAMPLE_FHIR = JSON.stringify({
    resourceType: 'Bundle',
    type: 'collection',
    entry: [
      { resource: { resourceType: 'Patient', id: 'AUS99', gender: 'female' } },
      {
        resource: {
          resourceType: 'Observation',
          id: 'obs-au-1',
          code: { coding: [{ system: 'http://loinc.org', code: '1558-6', display: 'Fasting glucose' }] },
          valueQuantity: { value: 265, unit: 'mg/dL' },
          interpretation: [{ coding: [{ code: 'HH' }] }],
          effectiveDateTime: '2026-12-05T07:30:00Z',
        },
      },
    ],
  }, null, 2);

  $('hl7-input').value = SAMPLE_HL7;
  $('fhir-input').value = SAMPLE_FHIR;
  $('btn-sample-hl7-lab').addEventListener('click', () => { $('hl7-input').value = SAMPLE_HL7; });
  $('btn-sample-fhir').addEventListener('click', () => { $('fhir-input').value = SAMPLE_FHIR; });

  $('btn-ingest-hl7').addEventListener('click', async () => {
    try {
      const res = await api('/api/hl7/ingest', { method: 'POST', body: JSON.stringify({ message: $('hl7-input').value }) });
      $('hl7-result').textContent = JSON.stringify(res, null, 2);
      $('hl7-result').classList.remove('hidden');
      showToast(`HL7 v2 ingested for ${res.code}`);
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('btn-ingest-fhir').addEventListener('click', async () => {
    try {
      const res = await api('/fhir/Bundle', { method: 'POST', body: $('fhir-input').value });
      $('fhir-result').textContent = JSON.stringify(res, null, 2);
      $('fhir-result').classList.remove('hidden');
      showToast(`FHIR Bundle ingested for ${res.code}`);
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('btn-validate-rail').addEventListener('click', async () => {
    try {
      const reg = $('region-select').value || 'SG';
      const res = await api(`/api/interop/validate-rail/${state.selectedPatient}?region=${encodeURIComponent(reg)}`);
      $('fhir-result').textContent = JSON.stringify(res, null, 2);
      $('fhir-result').classList.remove('hidden');
      showToast(`Rail validation (${res.region_code}): ${res.valid ? 'VALID' : 'ISSUES FOUND'}`);
    } catch (e) { showToast(e.message); }
  });

  $('btn-ingest-dicomweb').addEventListener('click', async () => {
    try {
      const sample = {
        '0020000D': { vr: 'UI', Value: ['1.2.840.113619.2.55.3.604688119.969.20261206'] },
        '00100020': { vr: 'LO', Value: [state.selectedPatient || 'CHN02'] },
        '00080060': { vr: 'CS', Value: ['CT'] },
        '00081030': { vr: 'LO', Value: ['Orthanc PACS Chest CT Follow-Up'] },
        '00080020': { vr: 'DA', Value: ['20261206'] },
        priority: 'urgent',
      };
      const res = await api('/api/dicomweb/studies', { method: 'POST', body: JSON.stringify(sample) });
      $('dicomweb-result').textContent = JSON.stringify(res, null, 2);
      $('dicomweb-result').classList.remove('hidden');
      showToast(`DICOMweb study ingested for ${res.code}`);
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('new-followup-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/followups', {
        method: 'POST',
        body: JSON.stringify({ code: $('fu-code').value, summary: $('fu-summary').value }),
      });
      $('fu-summary').value = '';
      showToast('Virtual follow-up scheduled');
      await refreshFollowupsAndAudit();
    } catch (e) { showToast(e.message); }
  });

  $('btn-ask-guide').addEventListener('click', async () => {
    try {
      const res = await api('/api/guide', {
        method: 'POST',
        body: JSON.stringify({ question: $('guide-q').value, lang: state.lang }),
      });
      $('guide-answer').textContent = `[${res.intent}] ${res.answer}`;
      $('guide-answer').classList.remove('hidden');
    } catch (e) { showToast(e.message); }
  });

  $('btn-speak-guide').addEventListener('click', () => {
    const txt = $('guide-answer').textContent;
    if (!txt || !('speechSynthesis' in window)) {
      showToast('Ask a question first or speech unavailable');
      return;
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(txt);
    u.lang = state.lang;
    window.speechSynthesis.speak(u);
  });

  $('btn-verify-audit').addEventListener('click', async () => {
    try {
      const res = await api('/api/audit/verify');
      $('audit-verify-result').textContent = res.valid
        ? `VERIFIED: ${res.checked} hash-chained audit entries intact (head ${res.head_hash.slice(0, 16)}...)`
        : `TAMPER DETECTED at id=${res.broken_at_id}: ${res.reason}`;
      $('audit-verify-result').classList.remove('hidden');
    } catch (e) { showToast(e.message); }
  });

  $('btn-load-audit').addEventListener('click', refreshFollowupsAndAudit);
  $('billing-region-select').addEventListener('change', refreshBilling);
  $('billing-cycle-select').addEventListener('change', refreshBilling);

  // ── Patient Portal staff review inbox ─────────────────────────────────────

  $('btn-portal-refresh').addEventListener('click', refreshPortal);

  $('portal-invite-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const code = $('portal-invite-patient').value;
    const pin = $('portal-invite-pin').value.trim();
    const ttl = Number($('portal-invite-ttl').value) || 72;
    if (!code) {
      showToast('Select a patient first');
      return;
    }
    if (pin && !/^\d{4,8}$/.test(pin)) {
      showToast('PIN must be 4 to 8 digits');
      return;
    }
    try {
      const body = { label: $('portal-invite-label').value.trim(), ttl_hours: ttl };
      if (pin) body.pin = pin;
      const res = await api(`/api/patients/${encodeURIComponent(code)}/portal-access`, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      const box = $('portal-invite-result');
      box.innerHTML = `
        <div class="item-head"><strong>Access issued for ${escapeHtml(res.patient_code)}</strong><span class="badge ok">One-time</span></div>
        <div class="small-txt mt-6"><strong>Access code:</strong> <code>${escapeHtml(res.access_code)}</code></div>
        <div class="small-txt mt-6"><strong>PIN:</strong> <code>${escapeHtml(res.pin)}</code></div>
        <div class="small-txt muted mt-6">Expires ${escapeHtml(res.expires_at)}. ${escapeHtml(res.notice || '')}</div>
      `;
      box.classList.remove('hidden');
      $('portal-invite-label').value = '';
      $('portal-invite-pin').value = '';
      showToast(`Portal access issued for ${res.patient_code}`);
      await refreshPortal();
    } catch (e) { showToast(e.message); }
  });

  $('portal-tokens-list').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-portal-revoke]');
    if (!btn) return;
    if (!window.confirm('Revoke this portal access? The patient will be signed out immediately.')) return;
    try {
      await api(`/api/patient-portal/tokens/${encodeURIComponent(btn.getAttribute('data-portal-revoke'))}/revoke`, {
        method: 'POST',
        body: '{}',
      });
      showToast('Portal access revoked');
      await refreshPortal();
    } catch (e) { showToast(e.message); }
  });

  $('portal-checkins-list').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-checkin-review]');
    if (!btn) return;
    const note = window.prompt('Review note (what action was taken?):', '') || '';
    if (!note.trim()) {
      showToast('A review note is required');
      return;
    }
    try {
      await api(`/api/patient-portal/checkins/${encodeURIComponent(btn.getAttribute('data-checkin-review'))}/review`, {
        method: 'POST',
        body: JSON.stringify({ note: note.trim() }),
      });
      showToast('Check-in review closed');
      await refreshPortal();
    } catch (e) { showToast(e.message); }
  });

  $('portal-requests-list').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-request-resolve]');
    if (!btn) return;
    const box = btn.closest('.item-box');
    const select = box ? box.querySelector('[data-request-status]') : null;
    const status = select ? select.value : 'acknowledged';
    const note = window.prompt(`Decision note for "${status}" (required):`, '') || '';
    if (!note.trim()) {
      showToast('A decision note is required');
      return;
    }
    const payload = { status, note: note.trim() };
    if (status === 'scheduled') {
      const suggested = box ? box.getAttribute('data-requested-for') || '' : '';
      const scheduledFor = window.prompt('Confirmed appointment datetime (ISO, e.g. 2026-12-20T10:00:00Z). Staff confirmation required; no auto-booking:', suggested ? `${suggested}T10:00:00Z` : '') || '';
      if (!scheduledFor.trim()) {
        showToast('A confirmed scheduled time is required before marking scheduled');
        return;
      }
      payload.scheduled_for = scheduledFor.trim();
    }
    try {
      const res = await api(`/api/patient-portal/requests/${encodeURIComponent(btn.getAttribute('data-request-resolve'))}/resolve`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      showToast(res && res.message ? res.message : `Request marked ${status}`);
      await refreshPortal();
      if (status === 'scheduled') await refreshFollowups();
    } catch (e) { showToast(e.message); }
  });

  // ── Public Consumer & Hospital Storefront ─────────────────────────────────

  // ── Bedside toolkit wiring ────────────────────────────────────────────────

  $('btn-toolkit-refresh').addEventListener('click', refreshToolkit);
  $('toolkit-calculator').addEventListener('change', renderToolkitForm);
  $('btn-toolkit-calculate').addEventListener('click', runToolkitCalculator);
  $('toolkit-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    runToolkitCalculator();
  });

  $('toolkit-case-learning').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-toolkit-answer]');
    if (!btn) return;
    submitToolkitAnswer(Number(btn.getAttribute('data-toolkit-answer')));
  });

  $('toolkit-subnav').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-toolkit-view]');
    if (!btn) return;
    setToolkitView(btn.getAttribute('data-toolkit-view'));
  });

  $('toolkit-ref-categories').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-toolkit-ref-category]');
    if (!btn) return;
    state.toolkitReferenceCategory = btn.getAttribute('data-toolkit-ref-category') || '';
    if (state.toolkitMeta) renderToolkitReferenceCategories(state.toolkitMeta.categories);
    await refreshToolkitReferences();
  });

  $('toolkit-playbook-categories').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-toolkit-playbook-category]');
    if (!btn) return;
    state.toolkitPlaybookCategory = btn.getAttribute('data-toolkit-playbook-category') || '';
    if (state.toolkitMeta) renderToolkitPlaybookCategories(state.toolkitMeta.playbook_categories);
    await refreshToolkitPlaybooks();
  });

  $('toolkit-ecg-categories').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-toolkit-ecg-category]');
    if (!btn) return;
    state.toolkitEcgCategory = btn.getAttribute('data-toolkit-ecg-category') || '';
    if (state.toolkitMeta) renderToolkitEcgCategories(state.toolkitMeta.ecg_categories);
    await refreshToolkitEcgRhythms();
  });

  $('toolkit-ecg-drill').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-toolkit-ecg-answer]');
    if (!btn) return;
    answerToolkitEcgDrill(btn.getAttribute('data-toolkit-ecg-answer'));
  });

  $('btn-toolkit-ecg-new').addEventListener('click', refreshToolkitEcgDrill);

  function renderOrderResult(order) {
    const box = $('store-order-result');
    box.classList.remove('hidden');
    if (order.status === 'active') {
      box.innerHTML = `
        <div class="item-head">
          <strong>Order Activated: ${order.order_uid} (${order.plan_code})</strong>
          <span class="badge ok">Active</span>
        </div>
        <div class="small-txt mt-6">
          <strong>Buyer:</strong> ${order.buyer_name} (${order.buyer_email}) ·
          <strong>Paid:</strong> ${order.currency} ${Number(order.total_amount).toFixed(2)} (incl. tax ${order.currency} ${Number(order.tax_amount).toFixed(2)})<br>
          <strong>License Key:</strong> <code>${order.license_key}</code> ·
          <strong>Participant Code:</strong> <code>${order.participant_code}</code><br>
          ${order.device_sync_token ? `<strong>Mobile Sync Token (save now):</strong> <code>${order.device_sync_token}</code><br>` : ''}
          ${order.portal_access_code ? `<strong>Patient Portal Access:</strong> <code>${order.portal_access_code}</code> · <strong>PIN:</strong> <code>${order.portal_pin}</code> · <strong>Tele-Consult Credits:</strong> ${order.teleconsult_credits || 0}<br>` : ''}
        </div>
        <div class="actions-row mt-8">
          <button type="button" class="btn primary small" id="btn-download-receipt">Download Receipt PDF</button>
          ${order.portal_access_code ? `<a class="btn ghost small" href="/portal" target="_blank" rel="noopener">Open Patient Portal</a>` : ''}
        </div>
      `;
      $('btn-download-receipt').addEventListener('click', async () => {
        try {
          const blob = await api(`/api/store/orders/${encodeURIComponent(order.order_uid)}/receipt.pdf`, {
            headers: { 'X-Order-Access-Token': order.order_access_token || '' },
          });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `khai-receipt-${order.order_uid}.pdf`;
          a.click();
          URL.revokeObjectURL(url);
        } catch (e) { showToast(e.message); }
      });
      return;
    }

    if (order.checkout_url) {
      box.innerHTML = `
        <strong>Redirecting to Live Payment Gateway...</strong><br>
        <a class="btn primary small" href="${escapeHtml(order.checkout_url)}" target="_blank" rel="noopener">Open Payment Gateway Checkout</a>
      `;
      return;
    }

    box.innerHTML = `
      <div class="item-head">
        <strong>Checkout Ready: ${order.order_uid} (${order.plan_code})</strong>
        <span class="badge medium">Sandbox Test Mode</span>
      </div>
      <div class="small-txt mt-6">
        Subtotal: ${order.currency} ${Number(order.subtotal).toFixed(2)} + Tax: ${order.currency} ${Number(order.tax_amount).toFixed(2)} =
        <strong>${order.currency} ${Number(order.total_amount).toFixed(2)}</strong> via <code>${order.payment_method}</code>.<br>
        <em>Live merchant keys (STRIPE_SECRET_KEY / RAZORPAY) are not set in this local environment; use Sandbox Confirm below to test full activation &amp; receipt generation.</em>
      </div>
      <div class="actions-row mt-8">
        <button type="button" class="btn primary small" id="btn-confirm-sandbox">Complete Sandbox Payment &amp; Activate</button>
      </div>
    `;
    $('btn-confirm-sandbox').addEventListener('click', async () => {
      try {
        const res = await api(`/api/store/checkout/${encodeURIComponent(order.order_uid)}/confirm-sandbox`, {
          method: 'POST',
          body: '{}',
          headers: { 'X-Order-Access-Token': order.order_access_token || '' },
        });
        renderOrderResult(res.order);
        showToast('Purchase complete — license & sync token activated!');
      } catch (e) { showToast(e.message); }
    });
  }

  async function loadPublicStorefront() {
    const reg = $('store-region-select').value || 'SG';
    const annual = $('store-cycle-select').value === 'annual' ? 1 : 0;
    const cat = await api(`/api/store/catalog?region=${encodeURIComponent(reg)}&annual=${annual}`);
    const addonsEl = $('co-addons-list');
    if (addonsEl) {
      addonsEl.innerHTML = (cat.consumer_addons || []).map((a) => `
        <label class="co-terms-label">
          <input type="checkbox" class="co-terms-input co-addon-check" value="${a.code}">
          <span class="small-txt"><strong>${a.name}</strong> (${a.symbol}${a.local_amount} · ${a.billing}) — ${a.detail}</span>
        </label>
      `).join('');
    }
    const list = state.storeAudience === 'consumer' ? cat.consumer_plans : cat.hospital_plans;
    const grid = $('store-plans-grid');
    grid.innerHTML = '';
    list.forEach((p) => {
      const card = document.createElement('div');
      card.className = 'plan-card';
      card.innerHTML = `
        <div>
          <div class="item-head"><strong>${p.name}</strong><span class="badge muted">${p.code}</span></div>
          <div class="plan-price mt-6">${p.pricing.formatted}</div>
          <div class="small-txt muted">${p.tagline}</div>
          <ul class="plan-features mt-8">${p.highlights.map((h) => `<li>${h}</li>`).join('')}</ul>
        </div>
      `;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn primary small';
      btn.textContent = p.pricing.monthly_equivalent === 0 ? 'Start Free Plan' : `Buy ${p.name}`;
      btn.addEventListener('click', () => {
        state.selectedStorePlan = p;
        $('store-checkout-box').classList.remove('hidden');
        $('store-order-result').classList.add('hidden');
        const cycle = $('store-cycle-select').value;
        const base = p.pricing.monthly_equivalent * (cycle === 'annual' ? 12 : 1);
        const tax = (base * p.pricing.tax_rate).toFixed(2);
        $('checkout-plan-title').textContent = `Checkout — ${p.name} (${cycle})`;
        $('checkout-price-summary').textContent =
          `Subtotal: ${p.pricing.symbol}${base.toLocaleString()} + ${p.pricing.tax_name}: ${p.pricing.symbol}${tax} · Region: ${cat.region_code}`;
      });
      card.appendChild(btn);
      grid.appendChild(card);
    });
  }

  const navBilling = $('nav-billing');
  if (navBilling) navBilling.addEventListener('click', () => { refreshBuyerReadiness(); refreshSalesLeads(); });

  $('store-aud-consumer').addEventListener('click', () => {
    state.storeAudience = 'consumer';
    $('store-aud-consumer').className = 'btn primary small';
    $('store-aud-hospital').className = 'btn ghost small';
    loadPublicStorefront();
  });
  $('store-aud-hospital').addEventListener('click', () => {
    state.storeAudience = 'hospital';
    $('store-aud-hospital').className = 'btn primary small';
    $('store-aud-consumer').className = 'btn ghost small';
    loadPublicStorefront();
  });
  $('store-region-select').addEventListener('change', loadPublicStorefront);
  $('store-cycle-select').addEventListener('change', loadPublicStorefront);
  $('btn-close-checkout').addEventListener('click', () => $('store-checkout-box').classList.add('hidden'));

  const b2bDemoForm = $('b2b-demo-form');
  if (b2bDemoForm) b2bDemoForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const result = $('b2b-demo-result');
    const submitBtn = $('btn-submit-demo');
    result.textContent = 'Submitting request...';
    if (submitBtn) submitBtn.disabled = true;
    const bedsRaw = $('lead-beds').value.trim();
    const body = {
      organization: $('lead-org').value,
      contact_name: $('lead-name').value,
      contact_email: $('lead-email').value,
      contact_phone: $('lead-phone').value,
      country: $('lead-country').value,
      role_title: $('lead-role').value,
      bed_count: bedsRaw === '' ? null : Number(bedsRaw),
      interests: Array.from($('lead-interest').selectedOptions).map((o) => o.value),
      timeline: $('lead-timeline').value,
      current_system: $('lead-system').value,
      message: $('lead-message').value,
      source: 'public_demo_panel',
    };
    try {
      const res = await api('/api/sales/demo-request', { method: 'POST', body: JSON.stringify(body) });
      result.innerHTML = `<strong>Request received (${escapeHtml(res.lead.lead_uid)}).</strong> ${escapeHtml(res.lead.next_step)}`;
      b2bDemoForm.reset();
      showToast('Demo request received');
    } catch (e) { result.textContent = e.message; showToast(e.message); }
    finally { if (submitBtn) submitBtn.disabled = false; }
  });

  async function refreshBuyerReadiness() {
    const box = $('readiness-box');
    if (!box) return;
    if (!state.user || state.user.role !== 'admin') {
      box.innerHTML = '<p class="muted small-txt">Admin sign-in required to view procurement readiness evidence.</p>';
      const badge = $('readiness-score');
      if (badge) { badge.textContent = 'Admin only'; badge.className = 'badge muted'; }
      return;
    }
    try {
      const data = await api('/api/admin/readiness');
      const sc = data.readiness_score || { passed: 0, total: 1, percent: 0 };
      const badge = $('readiness-score');
      if (badge) {
        badge.textContent = `${sc.percent}% controls ready (${sc.passed}/${sc.total})`;
        badge.className = 'badge ' + (sc.percent >= 80 ? 'ok' : 'medium');
      }
      const checks = (data.readiness_checks || []).map((c) => `<div class="item-box"><div class="item-head"><strong>${escapeHtml(c.label)}</strong><span class="badge ${c.ok ? 'ok' : 'warn'}">${c.ok ? 'Ready' : 'Review'}</span></div><div class="small-txt muted">${escapeHtml(c.detail || '')}</div></div>`).join('');
      const gaps = (data.evidence_gaps || []).map((g) => `<div class="item-box"><div class="item-head"><strong>${escapeHtml(g.label)}</strong><span class="badge warn">Not yet evidenced</span></div><div class="small-txt muted">${escapeHtml(g.detail || '')}</div></div>`).join('');
      const pipeline = data.sales_pipeline || { total_leads: 0, by_status: {} };
      const byStatus = Object.entries(pipeline.by_status || {}).map(([k, v]) => `${escapeHtml(k)}: ${escapeHtml(String(v))}`).join(' A\u00b7 ') || 'no leads yet';
      box.innerHTML = `<div class="small-txt muted">${escapeHtml(data.commercial_model)} ${escapeHtml(data.clinical_safety)}</div>
        <div class="small-txt mt-6"><strong>Security:</strong> ${escapeHtml(data.security_controls.csp)} A\u00b7 ${escapeHtml(data.security_controls.field_encryption)} A\u00b7 ${escapeHtml(data.security_controls.audit_log)}</div>
        <div class="small-txt muted mt-6">Evidence checks A\u00b7 audit chain ${data.audit_chain.ok ? 'verified (' + data.audit_chain.entries + ' entries)' : 'requires review'}. Config secrets are never shown.</div>
        <div class="small-txt muted mt-6"><strong>Clinical governance:</strong> intended use ${escapeHtml((data.clinical_governance || {}).intended_use_version || 'unversioned')} A\u00b7 ${escapeHtml(String(((data.clinical_governance || {}).oversight || {}).decisions_with_rationale || 0))} human decision(s) with recorded rationale; in-product evidence only, not certification.</div>
        <div class="small-txt muted mt-6"><strong>Sales pipeline:</strong> ${escapeHtml(String(pipeline.total_leads || 0))} total (${byStatus}).</div>
        <div class="small-txt mt-6"><strong>Not yet evidenced:</strong> ${escapeHtml(String((data.evidence_summary || {}).not_yet_evidenced || 0))} item(s). Config checks passing does not mean independent assurance or shipped multi-site capability.</div>
        <div class="list-stack mt-8">${checks}</div>
        <div class="list-stack mt-8">${gaps}</div>`;
    } catch (e) { box.textContent = e.message; }
  }

  async function refreshSalesLeads() {
    const list = $('sales-leads-list');
    if (!list) return;
    if (!state.user || !['admin', 'coordinator'].includes(state.user.role)) {
      list.innerHTML = '<p class="muted small-txt">Admin/coordinator sign-in required to view the sales pipeline.</p>';
      return;
    }
    try {
      const status = $('sales-lead-status-filter') ? $('sales-lead-status-filter').value : '';
      const data = await api('/api/sales/leads' + (status ? '?status=' + encodeURIComponent(status) : ''));
      if (!data.leads.length) { list.innerHTML = '<p class="muted small-txt">No demo/pilot requests yet.</p>'; return; }
      list.innerHTML = '';
      data.leads.forEach((lead) => {
        const el = document.createElement('div'); el.className = 'item-box';
        el.innerHTML = `<div class="item-head"><strong>${escapeHtml(lead.organization)}</strong><span class="badge ${lead.status === 'won' ? 'ok' : (lead.status === 'lost' || lead.status === 'spam' ? 'warn' : 'muted')}">${escapeHtml(lead.status)}</span></div>
          <div class="small-txt muted">${escapeHtml(lead.contact_name)} A\u00b7 ${escapeHtml(lead.contact_email)}${lead.contact_phone ? ' A\u00b7 ' + escapeHtml(lead.contact_phone) : ''}${lead.country ? ' A\u00b7 ' + escapeHtml(lead.country) : ''}${lead.bed_count ? ' A\u00b7 ' + escapeHtml(String(lead.bed_count)) + ' beds' : ''}</div>
          <div class="small-txt muted">${lead.role_title ? escapeHtml(lead.role_title) + ' A\u00b7 ' : ''}${lead.timeline ? escapeHtml(lead.timeline) + ' A\u00b7 ' : ''}${escapeHtml(lead.current_system || '')}</div>
          <div class="small-txt muted">${(lead.interests || []).map(escapeHtml).join(', ') || 'No interests selected'}</div>
          ${lead.message ? `<div class="small-txt">${escapeHtml(lead.message)}</div>` : ''}
          <div class="small-txt muted">${escapeHtml(lead.created_at)} A\u00b7 ${escapeHtml(lead.lead_uid)}</div>`;
        const row = document.createElement('div'); row.className = 'inline-actions mt-6';
        ['contacted', 'qualified', 'pilot_scheduled', 'won', 'lost'].forEach((st) => {
          const b = document.createElement('button'); b.type = 'button'; b.className = 'btn ghost small'; b.textContent = prettyLabel(st);
          b.addEventListener('click', async () => {
            try { await api(`/api/sales/leads/${encodeURIComponent(lead.lead_uid)}/status`, { method: 'POST', body: JSON.stringify({ status: st }) }); showToast('Lead updated'); refreshSalesLeads(); }
            catch (err) { showToast(err.message); }
          });
          row.appendChild(b);
        });
        el.appendChild(row); list.appendChild(el);
      });
    } catch (e) { list.textContent = e.message; }
  }

  const salesFilter = $('sales-lead-status-filter');
  if (salesFilter) salesFilter.addEventListener('change', refreshSalesLeads);
  const salesRefresh = $('btn-sales-leads-refresh');
  if (salesRefresh) salesRefresh.addEventListener('click', refreshSalesLeads);
  const pilotCsv = $('btn-pilot-csv');
  if (pilotCsv) pilotCsv.addEventListener('click', (ev) => {
    if (!state.token) { ev.preventDefault(); showToast('Sign in to download pilot KPIs.'); }
    else { ev.preventDefault(); api('/api/pilot/metrics.csv').then((blob) => {
      const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'khai-pilot-metrics.csv'; a.click(); URL.revokeObjectURL(url);
    }).catch((e) => showToast(e.message)); }
  });
  const leadsCsv = $('btn-leads-csv');
  if (leadsCsv) leadsCsv.addEventListener('click', (ev) => {
    ev.preventDefault();
    if (!state.user || !['admin', 'coordinator'].includes(state.user.role)) { showToast('Admin/coordinator sign-in required.'); return; }
    api('/api/sales/leads.csv').then((blob) => {
      const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'khai-sales-leads.csv'; a.click(); URL.revokeObjectURL(url);
    }).catch((e) => showToast(e.message));
  });

  $('store-checkout-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    $('checkout-error').classList.add('hidden');
    if (!state.selectedStorePlan) return;
    try {
      const res = await api('/api/store/checkout', {
        method: 'POST',
        body: JSON.stringify({
          buyer_name: $('co-name').value,
          buyer_email: $('co-email').value,
          plan_code: state.selectedStorePlan.code,
          billing_cycle: $('store-cycle-select').value,
          region_code: $('store-region-select').value,
          payment_method: $('co-method').value,
          accepted_terms: $('co-terms').checked,
          addons: Array.from(document.querySelectorAll('.co-addon-check:checked')).map((el) => el.value),
        }),
      });
      $('store-checkout-box').classList.add('hidden');
      renderOrderResult(res.order);
    } catch (e) {
      $('checkout-error').textContent = e.message;
      $('checkout-error').classList.remove('hidden');
    }
  });

  // Boot
  // Stakeholders / MR hub (compliance-first)
  async function refreshStakeholders() {
    try {
      const w = await api('/api/stakeholders/workspace');
      const comp = $('stakeholder-compliance-note');
      if (comp && w.compliance) comp.innerHTML = `<strong>Compliance guardrails:</strong> ${escapeHtml(w.compliance.note || '')} No per-prescription/per-recommendation kickbacks.`;

      const pList = $('stakeholder-profiles-list');
      if (pList) {
        pList.innerHTML = (w.profiles || []).length ? '' : '<p class="muted small-txt">No stakeholder profiles yet.</p>';
        (w.profiles || []).forEach((p) => {
          const el = document.createElement('div'); el.className = 'item-box';
          el.innerHTML = `<div class="item-head"><strong>${escapeHtml(p.name)}</strong><span class="badge">${escapeHtml(p.kind)}</span></div>
            <div class="small-txt muted">${escapeHtml(p.organization || '')}${p.territory ? ' · '+escapeHtml(p.territory) : ''}${p.linked_username ? ' · user: '+escapeHtml(p.linked_username) : ''}</div>
            ${p.notes ? `<div class="small-txt muted">${escapeHtml(p.notes)}</div>` : ''}`;
          pList.appendChild(el);
        });
      }
      const mrProfileSel = $('mr-profile-id');
      if (mrProfileSel) {
        const keep = mrProfileSel.value;
        const mrProfiles = (w.profiles || []).filter((p) => p.kind === 'medical_representative' || p.kind === 'pharma_company');
        mrProfileSel.innerHTML = '<option value="">Link MR profile (optional)</option>' + mrProfiles.map((p) => `<option value="${escapeHtml(p.profile_id)}">${escapeHtml(p.name)} (${escapeHtml(p.kind)})</option>`).join('');
        if (keep) mrProfileSel.value = keep;
      }

      const eList = $('mr-engagements-list');
      if (eList) {
        eList.innerHTML = (w.engagements || []).length ? '' : '<p class="muted small-txt">No MR engagements logged.</p>';
        (w.engagements || []).slice(0, 20).forEach((e) => {
          const el = document.createElement('div'); el.className = 'item-box';
          const status = e.status || 'requested';
          el.innerHTML = `<div class="item-head"><strong>${escapeHtml(e.subject || e.purpose || 'Engagement')}</strong><span class="badge ${status === 'completed' ? 'ok' : (status === 'requested' ? 'warn' : '')}">${escapeHtml(status)}</span></div>
            <div class="small-txt muted">${escapeHtml(e.company_name || 'Company n/a')} · ${escapeHtml(e.purpose || '')} · requested by ${escapeHtml(e.requested_by || '')}${e.clinician_username ? ' · clinician: '+escapeHtml(e.clinician_username) : ''}</div>
            ${e.scheduled_at ? `<div class="small-txt muted">Scheduled: ${escapeHtml(e.scheduled_at)}</div>` : ''}
            ${e.details ? `<div class="small-txt muted">${escapeHtml(e.details)}</div>` : ''}
            ${e.outcome_notes ? `<div class="small-txt muted">Outcome: ${escapeHtml(e.outcome_notes)}</div>` : ''}`;
          const actions = document.createElement('div'); actions.className = 'inline-actions mt-6';
          if (!['completed','cancelled','declined'].includes(status)) {
            const outcome = document.createElement('input'); outcome.type='text'; outcome.className='input-small'; outcome.placeholder='Outcome / schedule note (optional)'; outcome.id = `mr-outcome-${e.engagement_id}`;
            const schedule = document.createElement('input'); schedule.type='text'; schedule.className='input-small'; schedule.placeholder='Schedule (optional)'; schedule.value = e.scheduled_at || ''; schedule.id = `mr-schedule-${e.engagement_id}`;
            const row = document.createElement('div'); row.className = 'row-2 mt-6';
            row.appendChild(outcome); row.appendChild(schedule); el.appendChild(row);
            [['scheduled','Schedule'],['completed','Complete'],['declined','Decline']].forEach(([st,label]) => {
              if (status === st) return;
              const b = document.createElement('button'); b.type='button'; b.className='btn ghost small'; b.textContent = label;
              b.addEventListener('click', async () => {
                try {
                  await api(`/api/stakeholders/engagements/${encodeURIComponent(e.engagement_id)}/status`, { method:'POST', body: JSON.stringify({status: st, outcome_notes: outcome.value || '', scheduled_at: schedule.value || ''}) });
                  showToast('Engagement updated'); refreshStakeholders();
                } catch (err) { showToast(err.message); }
              });
              actions.appendChild(b);
            });
          }
          if (actions.children.length) el.appendChild(actions);
          eList.appendChild(el);
        });
      }

      const dList = $('disclosures-list');
      if (dList) {
        dList.innerHTML = (w.disclosures || []).length ? '' : '<p class="muted small-txt">No disclosures recorded.</p>';
        (w.disclosures || []).slice(0, 20).forEach((d) => {
          const el = document.createElement('div'); el.className='item-box';
          el.innerHTML = `<div class="item-head"><strong>${escapeHtml(d.company_name || 'Disclosure')}</strong><span class="badge">${escapeHtml(d.relationship_type || '')}</span></div>
            <div class="small-txt muted">${escapeHtml(d.username || '')} · ${escapeHtml(d.status || '')}${d.amount_range ? ' · '+escapeHtml(d.amount_range) : ''}</div>
            ${d.description ? `<div class="small-txt muted">${escapeHtml(d.description)}</div>` : ''}`;
          dList.appendChild(el);
        });
      }

      const progSel = $('incentive-program');
      if (progSel) {
        const keep = progSel.value;
        progSel.innerHTML = (w.programs || []).map((p) => `<option value="${escapeHtml(p.program_id)}">${escapeHtml(p.name)} (${escapeHtml(p.metric || '')})</option>`).join('');
        if (keep) progSel.value = keep;
      }
      const progList = $('incentive-programs-list');
      if (progList) {
        progList.innerHTML = (w.programs || []).map((p) => `<div class="small-txt muted">• ${escapeHtml(p.name)} <span class="badge">${escapeHtml(p.stakeholder_kind)}</span> — ${escapeHtml(p.reward_description || '')} <em>(${escapeHtml(p.compliance_note || '')})</em></div>`).join('');
      }
      const sum = $('incentive-summary');
      if (sum) {
        const leaders = (w.incentives && w.incentives.leaderboard) || [];
        const recent = (w.incentives && w.incentives.recent_events) || [];
        sum.innerHTML = `<div class="item-box"><strong>Leaderboard (compliant behaviors)</strong>${leaders.length ? '' : '<div class="small-txt muted">No incentive events yet.</div>'}${leaders.slice(0,8).map((r) => `<div class="small-txt muted">${escapeHtml(r.username)} (${escapeHtml(r.stakeholder_kind || 'n/a')}): ${escapeHtml(String(r.points || 0))} pts · ${escapeHtml(String(r.events || 0))} events</div>`).join('')}</div>
          <div class="item-box"><strong>Recent events</strong>${recent.length ? '' : '<div class="small-txt muted">No events.</div>'}${recent.slice(0,8).map((e) => `<div class="small-txt muted">${escapeHtml(e.username)} · ${escapeHtml(e.metric || '')} · +${escapeHtml(String(e.points || 0))}${e.note ? ' · '+escapeHtml(e.note) : ''}</div>`).join('')}</div>`;
      }
    } catch (e) { showToast(e.message); }
  }

  const spForm = $('stakeholder-profile-form');
  if (spForm) spForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/stakeholders/profiles', { method:'POST', body: JSON.stringify({ kind:$('st-kind').value, name:$('st-name').value, organization:$('st-org').value, territory:$('st-territory').value, contact_email:$('st-email').value, linked_username:$('st-linked').value, notes:$('st-notes').value }) });
      spForm.reset(); showToast('Stakeholder profile added'); refreshStakeholders();
    } catch (e) { showToast(e.message); }
  });
  const mrForm = $('mr-engagement-form');
  if (mrForm) mrForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/stakeholders/engagements', { method:'POST', body: JSON.stringify({ mr_profile_id:$('mr-profile-id').value, clinician_username:$('mr-clinician').value, company_name:$('mr-company').value, purpose:$('mr-purpose').value, subject:$('mr-subject').value, details:$('mr-details').value, scheduled_at:$('mr-schedule').value }) });
      mrForm.reset(); showToast('MR engagement logged'); refreshStakeholders();
    } catch (e) { showToast(e.message); }
  });
  const discForm = $('disclosure-form');
  if (discForm) discForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/stakeholders/disclosures', { method:'POST', body: JSON.stringify({ company_name:$('disc-company').value, relationship_type:$('disc-type').value, description:$('disc-desc').value, amount_range:$('disc-amount').value }) });
      discForm.reset(); showToast('Disclosure saved'); refreshStakeholders();
    } catch (e) { showToast(e.message); }
  });
  const ievForm = $('incentive-event-form');
  if (ievForm) ievForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await api('/api/stakeholders/incentives/events', { method:'POST', body: JSON.stringify({ program_id:$('incentive-program').value, username:$('incentive-username').value, note:$('incentive-note').value, evidence_ref:$('incentive-evidence').value }) });
      $('incentive-note').value = ''; $('incentive-evidence').value = ''; showToast('Incentive event recorded'); refreshStakeholders();
    } catch (e) { showToast(e.message); }
  });

  const nutritionForm = $('nutrition-upload-form');
  if (nutritionForm) {
    nutritionForm.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const t = nutritionStrings();
      const result = $('nutrition-result');
      if (result) result.textContent = '';
      const fileInput = $('nutrition-file');
      const consent = $('nutrition-consent');
      if (!fileInput.files || !fileInput.files[0]) { if (result) result.textContent = t('ui_meal_photo_file', 'Meal photo (JPEG, PNG or WebP)'); return; }
      if (!consent.checked) { if (result) result.textContent = t('ui_meal_photo_consent', 'Consent required'); return; }
      try {
        const fd = new FormData();
        fd.append('image', fileInput.files[0]);
        fd.append('notes', $('nutrition-notes').value.trim());
        fd.append('locale', state.lang || 'en');
        fd.append('consent_ack', 'true');
        await apiUpload(`/api/patients/${encodeURIComponent(state.selectedPatient)}/nutrition/analyses`, fd);
        if (result) result.textContent = t('ui_meal_photo_stored', 'Meal photo stored for review.');
        fileInput.value = '';
        consent.checked = false;
        $('nutrition-notes').value = '';
        await loadNutrition(state.selectedPatient);
      } catch (e) { if (result) result.textContent = e.message; showToast(e.message); }
    });
  }

  (async function init() {
    await loadMeta();
    await loadPublicStorefront();
    if (state.token && state.user) {
      try {
        await enterApp();
      } catch (_e) {
        doLogout();
      }
    }
  })();
})();
