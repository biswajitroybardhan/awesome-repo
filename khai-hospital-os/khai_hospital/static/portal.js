/* KHAI Patient Portal — CSP-safe, dependency-free client. */
(() => {
  "use strict";

  const TOKEN_KEY = "khai_portal_token";
  const LANG_KEY = "khai_portal_lang";
  const state = { token: sessionStorage.getItem(TOKEN_KEY) || "", meta: null, summary: null, lang: "en" };
  try {
    state.lang = localStorage.getItem(LANG_KEY) || "en";
  } catch (_error) {
    state.lang = "en";
  }

  function portalBundle() {
    const bundles = (state.meta && state.meta.i18n) || {};
    return bundles[state.lang] || bundles.en || { strings: {} };
  }

  function tr(key, fallback) {
    const s = portalBundle().strings || {};
    return s[key] != null && s[key] !== "" ? s[key] : (fallback != null ? fallback : "");
  }

  function applyPortalI18n() {
    const bundle = portalBundle();
    document.documentElement.lang = bundle.code || state.lang || "en";
    document.documentElement.dir = bundle.dir || "ltr";
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (!key) return;
      const v = tr(key, el.textContent);
      if (v !== "") el.textContent = v;
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      const key = el.getAttribute("data-i18n-aria");
      if (!key) return;
      const v = tr(key, el.getAttribute("aria-label"));
      if (v !== "") el.setAttribute("aria-label", v);
    });
    renderSymptoms();
  }

  function renderLangSelect() {
    const sel = $("portal-lang-select");
    if (!sel || !state.meta || !state.meta.i18n) return;
    sel.innerHTML = "";
    Object.values(state.meta.i18n).forEach((l) => {
      const opt = document.createElement("option");
      opt.value = l.code;
      opt.textContent = l.label + (l.reviewed ? "" : " [Draft]");
      if (l.code === state.lang) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  const EMERGENCY_SYMPTOMS = new Set([
    "chest_pain",
    "breathlessness",
    "fainting",
    "confusion",
    "one_sided_weakness",
    "severe_bleeding",
    "self_harm",
  ]);

  const SYMPTOMS = [
    ["chest_pain", "Chest pain or pressure"],
    ["breathlessness", "Severe breathlessness"],
    ["fainting", "Fainting or loss of consciousness"],
    ["confusion", "New confusion"],
    ["one_sided_weakness", "Sudden weakness or numbness on one side"],
    ["severe_bleeding", "Severe or uncontrolled bleeding"],
    ["self_harm", "Thoughts of self-harm"],
    ["fever", "Fever"],
    ["cough", "Cough"],
    ["sore_throat", "Sore throat"],
    ["nausea", "Nausea or vomiting"],
    ["diarrhoea", "Diarrhoea"],
    ["headache", "Headache"],
    ["dizziness", "Dizziness"],
    ["rash", "Rash"],
    ["swelling", "Swelling"],
    ["low_appetite", "Poor appetite"],
    ["tiredness", "Unusual tiredness"],
    ["pain", "Pain"],
    ["other", "Other symptom"],
  ];

  const CAREGIVER_SCOPES = ["adherence", "urgent_alerts", "urgent_readings", "medication_status"];
  const CAREGIVER_SCOPE_FALLBACKS = {
    adherence: "Missed-dose adherence",
    urgent_alerts: "Urgent check-in alerts",
    urgent_readings: "Urgent home readings",
    medication_status: "Medication discrepancy status",
  };

  const $ = (id) => document.getElementById(id);

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  function show(node, visible = true) {
    if (node) node.classList.toggle("hidden", !visible);
  }

  function setText(id, value) {
    const node = $(id);
    if (node) node.textContent = value === undefined || value === null || value === "" ? "—" : String(value);
  }

  function badge(text, kind) {
    return el("span", "badge " + (kind || "muted"), text);
  }

  function statusKind(status) {
    const map = {
      taken: "ok",
      scheduled: "muted",
      missed: "high",
      skipped: "medium",
      held: "muted",
      reviewed: "ok",
      resolved: "ok",
      completed: "ok",
      declined: "high",
      submitted: "pending",
      acknowledged: "medium",
      scheduled_visit: "medium",
    };
    return map[status] || "muted";
  }

  function pretty(value) {
    return String(value || "")
      .replace(/_/g, " ")
      .replace(/\b\w/g, (letter) => letter.toUpperCase());
  }

  let toastTimer = null;
  function toast(message, isError = false) {
    const node = $("toast");
    if (!node) return;
    node.textContent = message;
    node.classList.toggle("toast-error", Boolean(isError));
    show(node, true);
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => show(node, false), 5200);
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (state.token) headers.Authorization = "Bearer " + state.token;
    const response = await fetch(path, Object.assign({}, options, { headers }));
    let data = {};
    try {
      data = await response.json();
    } catch (_error) {
      data = {};
    }
    if (!response.ok) {
      const error = new Error(data.message || "Request failed (" + response.status + ")");
      error.status = response.status;
      error.payload = data;
      throw error;
    }
    return data;
  }

  function signInView(message) {
    show($("portal-app"), false);
    show($("portal-login-view"), true);
    show($("portal-session"), false);
    const errorNode = $("portal-login-error");
    if (message) {
      errorNode.textContent = message;
      show(errorNode, true);
    } else {
      show(errorNode, false);
    }
  }

  function signedInView() {
    show($("portal-login-view"), false);
    show($("portal-app"), true);
    show($("portal-session"), true);
    show($("portal-emergency"), true);
  }

  function signOut(message) {
    state.token = "";
    state.summary = null;
    sessionStorage.removeItem(TOKEN_KEY);
    signInView(message || "");
    setText("portal-code", "—");
    setText("portal-code-display", "—");
  }

  function renderMeta(meta) {
    state.meta = meta;
    if (meta && meta.demo) {
      $("portal-demo-code").value = meta.demo.access_code;
      $("portal-demo-pin").value = meta.demo.pin;
      const notice = $("portal-demo-notice");
      if (notice) notice.textContent = tr("portal_demo_notice", meta.demo.notice || "");
      show($("portal-demo"), true);
    } else {
      show($("portal-demo"), false);
    }
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const dateInput = $("portal-appt-date");
    if (dateInput) dateInput.min = tomorrow.toISOString().slice(0, 10);
  }

  function renderSymptoms() {
    const wrap = clear($("portal-checkin-symptoms"));
    SYMPTOMS.forEach(([key, label]) => {
      const item = el("label", "portal-check-item");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = key;
      box.id = "symptom-" + key;
      box.className = "portal-checkbox";
      const text = el("span", EMERGENCY_SYMPTOMS.has(key) ? "portal-emergency-label" : "", tr("sym_" + key, label));
      item.appendChild(box);
      item.appendChild(text);
      wrap.appendChild(item);
    });
  }

  function renderMedications(meds) {
    const wrap = clear($("portal-med-list"));
    setText("portal-med-count", meds.length + (meds.length === 1 ? " active medicine" : " active medicines"));
    if (!meds.length) {
      wrap.appendChild(el("div", "item-box muted", "No active medicine plans are visible. Ask your pharmacist if you expected one here."));
      return;
    }
    meds.forEach((med) => {
      const box = el("div", "item-box" + (med.high_alert ? " dose-high-alert" : ""));
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", med.medication_name));
      const tags = el("div", "chip-row");
      tags.appendChild(badge(med.dose || "dose not stated", "muted"));
      if (med.high_alert) tags.appendChild(badge("high alert", "high"));
      if (med.needs_review) tags.appendChild(badge("pharmacist review", "medium"));
      head.appendChild(tags);
      box.appendChild(head);
      if (med.instruction) box.appendChild(el("div", "small-txt mt-6", med.instruction));
      const meta = [];
      if (med.route) meta.push("Route: " + med.route);
      if (med.food_relation) meta.push("Food: " + pretty(med.food_relation));
      if (med.days_supply) meta.push("Supply: " + med.days_supply + " days");
      if (med.next_dose_local) meta.push("Next dose: " + med.next_dose_local);
      if (meta.length) box.appendChild(el("div", "small-txt muted mt-6", meta.join(" · ")));
      wrap.appendChild(box);
    });
  }

  function renderDoses(doses, engagement) {
    const wrap = clear($("portal-dose-list"));
    if (!doses.length) {
      wrap.appendChild(el("div", "item-box muted", "No scheduled doses in this window."));
      return;
    }
    doses.forEach((dose) => {
      const box = el("div", "item-box" + (dose.high_alert ? " dose-high-alert" : ""));
      const head = el("div", "item-head");
      const left = el("div");
      left.appendChild(el("strong", "", dose.medication_name || "Medicine"));
      left.appendChild(el("div", "small-txt muted", (dose.dose || "") + " · " + (dose.scheduled_local || "")));
      head.appendChild(left);
      head.appendChild(badge(dose.timing === "on_time" ? "taken on time" : pretty(dose.status), statusKind(dose.status)));
      box.appendChild(head);
      if (dose.window_local) box.appendChild(el("div", "small-txt muted mt-6", "Window: " + dose.window_local));
      if (dose.overdue) box.appendChild(el("div", "small-txt portal-overdue mt-6", "This dose window has passed. Record what actually happened."));
      if (dose.high_alert) box.appendChild(el("div", "small-txt muted mt-6", "High-alert medicine: staff verify this record."));

      if (dose.can_confirm && engagement) {
        const actions = el("div", "actions-row mt-8");
        const taken = el("button", "btn primary small", "Taken");
        taken.type = "button";
        taken.addEventListener("click", () => recordDose(dose.id, "taken", ""));
        const skipped = el("button", "btn small", "Skipped");
        skipped.type = "button";
        skipped.addEventListener("click", () => {
          const reason = window.prompt("Please give a short reason for skipping this dose:");
          if (reason === null) return;
          if (!reason.trim()) {
            toast("A reason is required when skipping a dose", true);
            return;
          }
          recordDose(dose.id, "skipped", reason.trim());
        });
        actions.appendChild(taken);
        actions.appendChild(skipped);
        box.appendChild(actions);
      }
      wrap.appendChild(box);
    });
  }

  async function recordDose(doseId, action, notes) {
    try {
      await api("/api/portal/doses/" + encodeURIComponent(doseId) + "/record", {
        method: "POST",
        body: JSON.stringify({ action, notes }),
      });
      toast("Dose recorded as " + action + ". Thank you.");
      await loadSummary();
    } catch (error) {
      toast(error.message, true);
    }
  }

  function renderGaps(gaps) {
    const wrap = clear($("portal-gaps"));
    if (!gaps.length) {
      wrap.appendChild(el("div", "item-box muted", "No care reminders right now."));
      return;
    }
    gaps.forEach((gap) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", gap.title));
      head.appendChild(badge(gap.priority, gap.priority));
      box.appendChild(head);
      box.appendChild(el("div", "small-txt mt-6", gap.detail));
      if (gap.action) box.appendChild(el("div", "small-txt muted mt-6", gap.action));
      wrap.appendChild(box);
    });
  }

  function buildResultExplanation(exp) {
    const panel = el("div", "portal-explain mt-8");
    panel.appendChild(el("strong", "", tr("ui_plain_language_explanation", "Plain-language explanation")));
    panel.appendChild(el("div", "small-txt mt-6", tr("explain_" + exp.rule_id + "_what", exp.what_it_checks)));
    panel.appendChild(el("div", "small-txt mt-6", tr("explain_plain", exp.plain_language)));
    panel.appendChild(el("div", "small-txt muted mt-6", tr("explain_disclaimer", exp.disclaimer)));
    const src = exp.source;
    if (src && typeof src.source_url === "string" && src.source_url.startsWith("https://")) {
      const link = document.createElement("a");
      link.className = "small-txt";
      link.href = src.source_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = (src.source_name || "Reference") + " — " + tr("ui_source_link_label", "General reference (opens in a new tab)");
      panel.appendChild(link);
    }
    return panel;
  }

  function renderResults(results, explanations) {
    const wrap = clear($("portal-results"));
    if (!results.length) {
      wrap.appendChild(el("div", "item-box muted", "No clinician-signed reports have been released yet."));
      return;
    }
    const byUid = new Map((explanations || []).map((item) => [item.study_uid, item]));
    results.forEach((result) => {
      const box = el("div", "item-box");
      if (result.study_uid) box.setAttribute("data-study-uid", result.study_uid);
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", (result.modality ? result.modality + " · " : "") + (result.study_type || "Report")));
      head.appendChild(badge("released", "ok"));
      box.appendChild(head);
      box.appendChild(el("div", "small-txt muted mt-6", "Released " + (result.released_at || "") + (result.signed_by ? " · " + result.signed_by : "")));
      box.appendChild(el("div", "portal-report mt-8", result.report));
      if (result.release_note) box.appendChild(el("div", "small-txt muted mt-6", result.release_note));
      const exp = byUid.get(result.study_uid);
      if (exp) box.appendChild(buildResultExplanation(exp));
      wrap.appendChild(box);
    });
  }

  function renderFollowups(followups) {
    const wrap = clear($("portal-followups"));
    if (!followups.length) {
      wrap.appendChild(el("div", "item-box muted", "No follow-up appointments on file."));
      return;
    }
    followups.forEach((item) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", pretty(item.followup_type || "Follow-up")));
      head.appendChild(badge(pretty(item.status || "scheduled"), statusKind(item.status)));
      box.appendChild(head);
      box.appendChild(el("div", "small-txt mt-6", (item.channel ? pretty(item.channel) + " · " : "") + (item.scheduled_for || "time not set")));
      if (item.summary) box.appendChild(el("div", "small-txt muted mt-6", item.summary));
      wrap.appendChild(box);
    });
  }

  function renderRequests(requests) {
    const wrap = clear($("portal-requests"));
    setText("portal-open-requests-val", requests.filter((req) => ["submitted", "acknowledged", "scheduled"].includes(req.status)).length);
    if (!requests.length) {
      wrap.appendChild(el("div", "item-box muted", "You have not sent any requests."));
      return;
    }
    requests.forEach((req) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      const title = req.request_type === "refill" ? "Refill: " + (req.medication_name || "medicine") : "Appointment request";
      head.appendChild(el("strong", "", title));
      head.appendChild(badge(pretty(req.status), statusKind(req.status)));
      box.appendChild(head);
      const bits = [];
      if (req.requested_for) bits.push("Preferred: " + req.requested_for);
      if (req.preferred_window && req.preferred_window !== "any") bits.push(pretty(req.preferred_window));
      if (req.mode) bits.push(pretty(req.mode));
      if (req.created_at) bits.push("Sent " + req.created_at);
      if (bits.length) box.appendChild(el("div", "small-txt muted mt-6", bits.join(" · ")));
      if (req.reason) box.appendChild(el("div", "small-txt mt-6", req.reason));
      if (req.resolution_note) box.appendChild(el("div", "small-txt mt-6", "Care team: " + req.resolution_note));
      wrap.appendChild(box);
    });
  }

  function renderEducation(items) {
    const wrap = clear($("portal-education"));
    if (!items.length) {
      wrap.appendChild(el("div", "item-box muted", "Education cards are not available."));
      return;
    }
    items.forEach((card) => {
      const box = el("div", "item-box");
      box.appendChild(el("strong", "", card.title));
      box.appendChild(el("div", "small-txt mt-6", card.summary));
      if (Array.isArray(card.checklist) && card.checklist.length) {
        const list = el("ul", "portal-checklist");
        card.checklist.forEach((line) => list.appendChild(el("li", "", line)));
        box.appendChild(list);
      }
      wrap.appendChild(box);
    });
  }

  function renderRefillOptions(meds) {
    const select = clear($("portal-refill-order"));
    if (!meds.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "No active medicine available";
      select.appendChild(option);
      select.disabled = true;
      return;
    }
    select.disabled = false;
    meds.forEach((med) => {
      const option = document.createElement("option");
      option.value = med.order_uid;
      option.textContent = med.medication_name + (med.dose ? " — " + med.dose : "");
      select.appendChild(option);
    });
  }

  function renderSummary(summary) {
    state.summary = summary;
    const patient = summary.patient || {};
    signedInView();
    setText("portal-code", patient.code || "—");
    setText("portal-code-display", patient.code || "—");
    const consent = summary.consent || {};
    setText(
      "portal-consent-line",
      consent.purpose
        ? "Consent: " + pretty(consent.purpose) + " · version " + (consent.version || "") + " · granted " + (consent.granted_at || "")
        : "Consent information is not available."
    );
    const adherence = summary.adherence || {};
    const pct = Number(adherence.adherence_pct || 0);
    const onTime = Number(adherence.on_time_pct || 0);
    setText("portal-adherence-val", Math.round(pct) + "%");
    setText("portal-ontime-val", Math.round(onTime) + "%");
    setText("portal-credits-val", summary.teleconsult_credits || 0);

    const engagement = Boolean(summary.features && summary.features.patient_engagement);
    document.querySelectorAll(".engagement-only").forEach((node) => show(node, engagement));
    show($("portal-engagement-off"), !engagement);
    const cgCard = $("portal-caregiver-card");
    if (cgCard) show(cgCard, Boolean(summary.features && summary.features.caregiver_circle));

    renderMedications(summary.medications || []);
    renderDoses(summary.doses || [], engagement);
    renderGaps(summary.care_gaps || []);
    renderResults(summary.results || [], summary.result_explanations || []);
    renderFollowups(summary.followups || []);
    renderRequests(summary.requests || []);
    renderEducation(summary.education || []);
    renderRefillOptions(summary.medications || []);

    if (summary.safety_notice) $("portal-safety").textContent = summary.safety_notice;
    if (engagement) loadTrends();
    if (summary.features && summary.features.caregiver_circle) loadCaregivers();
  }

  async function loadTrends() {
    const box = $("portal-trends-box");
    if (!box) return;
    try {
      const t = await api("/api/portal/trends");
      const parts = [
        "14d logs: " + t.days_logged_14d,
        t.avg_bp_sys ? "Avg BP: " + t.avg_bp_sys + "/" + (t.avg_bp_dia || "—") + " mmHg" : "",
        t.avg_glucose ? "Avg Sugar: " + t.avg_glucose + " mg/dL" : "",
      ].filter(Boolean);
      box.textContent = parts.join(" · ") + (t.prompts && t.prompts[0] ? " — " + t.prompts[0] : "");
    } catch (_e) {
      box.textContent = "";
    }
  }

  function caregiverScopeLabel(scope) {
    return tr("ui_scope_" + scope, CAREGIVER_SCOPE_FALLBACKS[scope] || scope);
  }

  function selectedCaregiverScopes(root, selector) {
    return Array.from(root.querySelectorAll(selector)).filter((node) => node.checked).map((node) => node.value);
  }

  async function loadCaregivers() {
    const box = $("portal-caregivers-list");
    if (!box) return;
    try {
      const res = await api("/api/portal/caregivers");
      clear(box);
      (res.caregivers || []).forEach((cg) => {
        const item = el("div", "item-box");
        const row = el("div", "item-head");
        row.appendChild(el("strong", "", cg.caregiver_name + " (" + cg.relationship + ")"));
        row.appendChild(badge(cg.status, cg.status === "active" ? "ok" : "muted"));
        item.appendChild(row);

        const scopes = Array.isArray(cg.consent_scopes) ? cg.consent_scopes : [];
        const shared = scopes.length ? scopes.map(caregiverScopeLabel).join(" · ") : tr("ui_none", "None");
        item.appendChild(el("div", "small-txt muted", tr("ui_shared", "Shared: ") + shared));

        if (cg.status === "active") {
          const details = document.createElement("details");
          details.appendChild(el("summary", "small-txt", tr("ui_manage_consent", "Manage consent")));
          const form = document.createElement("form");
          form.className = "stack small-gap mt-8";
          form.setAttribute("data-cg-uid", cg.caregiver_uid);
          const grid = el("div", "portal-check-grid");
          CAREGIVER_SCOPES.forEach((scope) => {
            const label = el("label", "portal-check-item");
            const checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.className = "portal-checkbox";
            checkbox.value = scope;
            checkbox.setAttribute("data-cg-edit-scope", scope);
            checkbox.checked = scopes.includes(scope);
            label.appendChild(checkbox);
            label.appendChild(el("span", "", caregiverScopeLabel(scope)));
            grid.appendChild(label);
          });
          form.appendChild(grid);
          const save = el("button", "btn small primary", tr("ui_save_consent", "Save consent"));
          save.type = "submit";
          form.appendChild(save);
          details.appendChild(form);
          item.appendChild(details);

          const revoke = el("button", "btn small", tr("ui_revoke_caregiver", "Revoke access"));
          revoke.type = "button";
          revoke.setAttribute("data-cg-revoke", cg.caregiver_uid);
          item.appendChild(revoke);
        }
        box.appendChild(item);
      });
    } catch (_e) {
      clear(box);
    }
  }

  async function loadSummary() {
    try {
      const summary = await api("/api/portal/summary");
      renderSummary(summary);
    } catch (error) {
      if (error.status === 401 || error.status === 403) {
        signOut(error.status === 403 ? error.message : "Your session expired. Please sign in again.");
      } else if (error.status === 402) {
        signOut(error.message);
      } else {
        toast(error.message, true);
      }
    }
  }

  async function handleLogin(event) {
    event.preventDefault();
    show($("portal-login-error"), false);
    const accessCode = $("portal-access-code").value.trim();
    const pin = $("portal-pin").value.trim();
    if (!accessCode || !pin) {
      $("portal-login-error").textContent = "Access code and PIN are required.";
      show($("portal-login-error"), true);
      return;
    }
    const button = event.submitter || $("portal-login-form").querySelector("button[type='submit']");
    if (button) button.disabled = true;
    try {
      const result = await api("/api/portal/login", {
        method: "POST",
        body: JSON.stringify({ access_code: accessCode, pin }),
      });
      state.token = result.token;
      sessionStorage.setItem(TOKEN_KEY, result.token);
      $("portal-pin").value = "";
      await loadSummary();
    } catch (error) {
      $("portal-login-error").textContent = error.message;
      show($("portal-login-error"), true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function checkedSymptoms() {
    return Array.from(document.querySelectorAll("#portal-checkin-symptoms input[type='checkbox']:checked")).map((box) => box.value);
  }

  function numberOrNull(id) {
    const value = $(id).value.trim();
    return value === "" ? null : Number(value);
  }

  async function handleCheckin(event) {
    event.preventDefault();
    const responseNode = $("portal-checkin-response");
    show(responseNode, false);
    responseNode.classList.remove("emergency-callout");
    const symptoms = checkedSymptoms();
    const notes = $("portal-checkin-notes").value.trim();
    if (!symptoms.length && !notes) {
      toast("Choose at least one symptom or add a short note", true);
      return;
    }
    const payload = {
      symptoms,
      notes,
      severity: Number($("portal-checkin-severity").value || 2),
      temperature_c: numberOrNull("portal-checkin-temp"),
      spo2: numberOrNull("portal-checkin-spo2"),
      systolic: numberOrNull("portal-checkin-sys"),
      diastolic: numberOrNull("portal-checkin-dia"),
    };
    try {
      const result = await api("/api/portal/checkins", { method: "POST", body: JSON.stringify(payload) });
      responseNode.textContent = result.response || "Your check-in was sent for review.";
      if (result.emergency) responseNode.classList.add("emergency-callout");
      show(responseNode, true);
      $("portal-checkin-notes").value = "";
      $("portal-checkin-temp").value = "";
      $("portal-checkin-spo2").value = "";
      $("portal-checkin-sys").value = "";
      $("portal-checkin-dia").value = "";
      document.querySelectorAll("#portal-checkin-symptoms input[type='checkbox']").forEach((box) => {
        box.checked = false;
      });
      toast("Check-in sent for " + (result.urgency || "review"));
      await loadSummary();
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function handleRefill(event) {
    event.preventDefault();
    const resultNode = $("portal-refill-result");
    show(resultNode, false);
    const orderUid = $("portal-refill-order").value;
    if (!orderUid) {
      toast("No active medicine is available to request", true);
      return;
    }
    try {
      const result = await api("/api/portal/refills", {
        method: "POST",
        body: JSON.stringify({ order_uid: orderUid, note: $("portal-refill-note").value.trim() }),
      });
      resultNode.textContent = result.message || "Your refill request was sent.";
      show(resultNode, true);
      $("portal-refill-note").value = "";
      await loadSummary();
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function handleAppointment(event) {
    event.preventDefault();
    const resultNode = $("portal-appt-result");
    show(resultNode, false);
    const requestedFor = $("portal-appt-date").value;
    const reason = $("portal-appt-reason").value.trim();
    if (!requestedFor && !reason) {
      toast("Choose a preferred date or describe what you need", true);
      return;
    }
    try {
      const result = await api("/api/portal/appointments", {
        method: "POST",
        body: JSON.stringify({
          requested_for: requestedFor,
          preferred_window: $("portal-appt-window").value,
          mode: $("portal-appt-mode").value,
          reason,
          use_credit: Boolean($("portal-appt-use-credit") && $("portal-appt-use-credit").checked),
        }),
      });
      resultNode.textContent = result.message || "Your appointment request was sent.";
      show(resultNode, true);
      $("portal-appt-reason").value = "";
      await loadSummary();
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function init() {
    const langSel = $("portal-lang-select");
    if (langSel) {
      langSel.addEventListener("change", (ev) => {
        state.lang = ev.target.value;
        try {
          localStorage.setItem(LANG_KEY, state.lang);
        } catch (_error) {
          /* Storage can be unavailable in private browsing; keep the in-memory locale. */
        }
        applyPortalI18n();
        if (state.token) loadCaregivers();
      });
    }
    try {
      const meta = await api("/api/portal/meta");
      renderMeta(meta);
    } catch (_error) {
      renderMeta({});
    }
    renderLangSelect();
    applyPortalI18n();

    $("portal-login-form").addEventListener("submit", handleLogin);
    $("portal-signout").addEventListener("click", () => signOut(tr("portal_signed_out", "You have signed out.")));
    $("portal-print").addEventListener("click", () => window.print());
    $("portal-checkin-form").addEventListener("submit", handleCheckin);
    $("portal-refill-form").addEventListener("submit", handleRefill);
    $("portal-appointment-form").addEventListener("submit", handleAppointment);

    const vitalsForm = $("portal-vitals-form");
    if (vitalsForm) {
      vitalsForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("/api/portal/readings", {
            method: "POST",
            body: JSON.stringify({
              bp_sys: numberOrNull("pv-sys"),
              bp_dia: numberOrNull("pv-dia"),
              glucose: numberOrNull("pv-glu"),
              glucose_context: $("pv-gctx").value,
              pulse: numberOrNull("pv-pulse"),
              weight: numberOrNull("pv-weight"),
              note: $("pv-note").value.trim(),
            }),
          });
          const out = $("portal-vitals-result");
          out.textContent = res.urgent_notice || ("Saved vitals for " + res.date);
          out.classList.toggle("emergency-callout", Boolean(res.urgent_notice));
          show(out, true);
          ["pv-sys", "pv-dia", "pv-glu", "pv-pulse", "pv-weight", "pv-note"].forEach((id) => { $(id).value = ""; });
          await loadSummary();
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const qrForm = $("portal-qr-form");
    if (qrForm) {
      qrForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("/api/portal/verify-dispense-qr", {
            method: "POST",
            body: JSON.stringify({ qr_token: $("portal-qr-input").value.trim() }),
          });
          const out = $("portal-qr-result");
          out.textContent = "Verified: " + res.medication_name + " (" + res.dose + ") — handover confirmed.";
          show(out, true);
          $("portal-qr-input").value = "";
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const cgForm = $("portal-caregiver-form");
    if (cgForm) {
      cgForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        try {
          const scopes = selectedCaregiverScopes(cgForm, "[data-cg-scope]:checked");
          const res = await api("/api/portal/caregivers", {
            method: "POST",
            body: JSON.stringify({
              caregiver_name: $("pcg-name").value.trim(),
              relationship: $("pcg-rel").value,
              consent_scopes: scopes,
            }),
          });
          const out = $("portal-cg-invite-result");
          out.textContent = tr("ui_caregiver_code_share_once", "Caregiver code (share once): ") + res.caregiver_code;
          show(out, true);
          $("pcg-name").value = "";
          cgForm.querySelectorAll("[data-cg-scope]").forEach((input) => { input.checked = true; });
          await loadCaregivers();
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const cgList = $("portal-caregivers-list");
    if (cgList) {
      cgList.addEventListener("submit", async (ev) => {
        const form = ev.target.closest("form[data-cg-uid]");
        if (!form) return;
        ev.preventDefault();
        try {
          await api("/api/portal/caregivers/" + encodeURIComponent(form.getAttribute("data-cg-uid")) + "/scopes", {
            method: "POST",
            body: JSON.stringify({ consent_scopes: selectedCaregiverScopes(form, "[data-cg-edit-scope]:checked") }),
          });
          const out = $("portal-cg-invite-result");
          if (out) {
            out.textContent = tr("ui_consent_updated", "Consent updated. The caregiver digest now reflects your choices.");
            show(out, true);
          }
          await loadCaregivers();
        } catch (err) {
          toast(err.message, true);
        }
      });
      cgList.addEventListener("click", async (ev) => {
        const btn = ev.target.closest("[data-cg-revoke]");
        if (!btn) return;
        if (!window.confirm(tr("ui_confirm_revoke_caregiver", "Revoke this caregiver's access? They will lose digest access immediately."))) return;
        try {
          await api("/api/portal/caregivers/" + encodeURIComponent(btn.getAttribute("data-cg-revoke")) + "/revoke", { method: "POST" });
          const out = $("portal-cg-invite-result");
          if (out) {
            out.textContent = tr("ui_caregiver_access_revoked", "Caregiver access revoked.");
            show(out, true);
          }
          await loadCaregivers();
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const emBtn = $("portal-emergency-pdf");
    if (emBtn) {
      emBtn.addEventListener("click", async () => {
        try {
          const resp = await fetch("/api/portal/emergency-card.pdf", { headers: { Authorization: "Bearer " + state.token } });
          if (!resp.ok) throw new Error("Could not download emergency card");
          const blob = await resp.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = "khai-emergency-card.pdf";
          a.click();
          URL.revokeObjectURL(url);
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const fhirBtn = $("portal-export-fhir");
    if (fhirBtn) {
      fhirBtn.addEventListener("click", async () => {
        try {
          const bundle = await api("/api/portal/fhir");
          const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = "khai-my-health-record-fhir.json";
          a.click();
          URL.revokeObjectURL(url);
        } catch (err) {
          toast(err.message, true);
        }
      });
    }

    const fill = $("portal-demo-fill");
    if (fill) {
      fill.addEventListener("click", () => {
        $("portal-access-code").value = $("portal-demo-code").value;
        $("portal-pin").value = $("portal-demo-pin").value;
        $("portal-access-code").focus();
      });
    }

    if (state.token) {
      await loadSummary();
    } else {
      signInView("");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
