/* KHAI Patient Portal — CSP-safe, dependency-free client. */
(() => {
  "use strict";

  const TOKEN_KEY = "khai_portal_token";
  const LANG_KEY = "khai_portal_lang";
  const state = { token: sessionStorage.getItem(TOKEN_KEY) || "", meta: null, summary: null, lang: "en", chosenSlot: "" };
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

  function trf(key, fallback, vars) {
    let text = tr(key, fallback);
    Object.keys(vars || {}).forEach((name) => {
      text = text.split("{" + name + "}").join(String(vars[name]));
    });
    return text;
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
      opt.textContent = l.label + (l.reviewed ? "" : tr("ui_draft_suffix", " [Draft]"));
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

  function statusText(value) {
    const key = "ui_status_" + String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "_");
    return tr(key, pretty(value));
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

  async function apiUpload(path, formData) {
    const headers = {};
    if (state.token) headers.Authorization = "Bearer " + state.token;
    const response = await fetch(path, { method: "POST", headers, body: formData });
    let data = {};
    try { data = await response.json(); } catch (_e) { data = {}; }
    if (!response.ok) {
      const error = new Error(data.message || "Request failed (" + response.status + ")");
      error.status = response.status;
      error.payload = data;
      throw error;
    }
    return data;
  }

  async function fetchImageDataUrl(path) {
    const headers = {};
    if (state.token) headers.Authorization = "Bearer " + state.token;
    const response = await fetch(path, { headers });
    if (!response.ok) throw new Error("Could not load photo (" + response.status + ")");
    const blob = await response.blob();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("Could not load photo"));
      reader.readAsDataURL(blob);
    });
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
    setText(
      "portal-med-count",
      meds.length === 1
        ? trf("ui_active_medicine_count", "{count} active medicine", { count: meds.length })
        : trf("ui_active_medicines_count", "{count} active medicines", { count: meds.length })
    );
    if (!meds.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_active_medicines", "No active medicine plans are visible. Ask your pharmacist if you expected one here.")));
      return;
    }
    meds.forEach((med) => {
      const box = el("div", "item-box" + (med.high_alert ? " dose-high-alert" : ""));
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", med.medication_name));
      const tags = el("div", "chip-row");
      tags.appendChild(badge(med.dose || tr("ui_dose_not_stated", "dose not stated"), "muted"));
      if (med.high_alert) tags.appendChild(badge(tr("ui_high_alert", "high alert"), "high"));
      if (med.needs_review) tags.appendChild(badge(tr("ui_pharmacist_review", "pharmacist review"), "medium"));
      head.appendChild(tags);
      box.appendChild(head);
      if (med.instruction) box.appendChild(el("div", "small-txt mt-6", med.instruction));
      const meta = [];
      if (med.route) meta.push(trf("ui_meta_route", "Route: {value}", { value: med.route }));
      if (med.food_relation) meta.push(trf("ui_meta_food", "Food: {value}", { value: statusText(med.food_relation) }));
      if (med.days_supply) meta.push(trf("ui_meta_supply", "Supply: {count} days", { count: med.days_supply }));
      if (med.next_dose_local) meta.push(trf("ui_meta_next_dose", "Next dose: {value}", { value: med.next_dose_local }));
      if (meta.length) box.appendChild(el("div", "small-txt muted mt-6", meta.join(" · ")));
      wrap.appendChild(box);
    });
  }

  function renderDoses(doses, engagement) {
    const wrap = clear($("portal-dose-list"));
    if (!doses.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_scheduled_doses", "No scheduled doses in this window.")));
      return;
    }
    doses.forEach((dose) => {
      const box = el("div", "item-box" + (dose.high_alert ? " dose-high-alert" : ""));
      const head = el("div", "item-head");
      const left = el("div");
      left.appendChild(el("strong", "", dose.medication_name || tr("ui_medicine", "Medicine")));
      left.appendChild(el("div", "small-txt muted", (dose.dose || "") + " · " + (dose.scheduled_local || "")));
      head.appendChild(left);
      head.appendChild(badge(dose.timing === "on_time" ? tr("ui_taken_on_time", "Taken on time") : statusText(dose.status), statusKind(dose.status)));
      box.appendChild(head);
      if (dose.window_local) box.appendChild(el("div", "small-txt muted mt-6", trf("ui_meta_window", "Window: {value}", { value: dose.window_local })));
      if (dose.overdue) box.appendChild(el("div", "small-txt portal-overdue mt-6", tr("ui_overdue_dose", "This dose window has passed. Record what actually happened.")));
      if (dose.high_alert) box.appendChild(el("div", "small-txt muted mt-6", tr("ui_high_alert_dose_note", "High-alert medicine: staff verify this record.")));

      if (dose.can_confirm && engagement) {
        const actions = el("div", "actions-row mt-8");
        const taken = el("button", "btn primary small", tr("ui_taken", "Taken"));
        taken.type = "button";
        taken.addEventListener("click", () => recordDose(dose.id, "taken", ""));
        const skipped = el("button", "btn small", tr("ui_skipped", "Skipped"));
        skipped.type = "button";
        skipped.addEventListener("click", () => {
          const reason = window.prompt(tr("ui_skip_reason_prompt", "Please give a short reason for skipping this dose:"));
          if (reason === null) return;
          if (!reason.trim()) {
            toast(tr("ui_skip_reason_required", "A reason is required when skipping a dose"), true);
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
      toast(trf("ui_dose_recorded", "Dose recorded as {action}. Thank you.", { action: statusText(action) }));
      await loadSummary();
    } catch (error) {
      toast(error.message, true);
    }
  }

  function renderGaps(gaps) {
    const wrap = clear($("portal-gaps"));
    if (!gaps.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_care_reminders", "No care reminders right now.")));
      return;
    }
    gaps.forEach((gap) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", gap.title));
      head.appendChild(badge(statusText(gap.priority), gap.priority));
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
      link.textContent = (src.source_name || tr("ui_reference_fallback", "Reference")) + " — " + tr("ui_source_link_label", "General reference (opens in a new tab)");
      panel.appendChild(link);
    }
    return panel;
  }

  function renderResults(results, explanations) {
    const wrap = clear($("portal-results"));
    if (!results.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_released_results", "No clinician-signed reports have been released yet.")));
      return;
    }
    const byUid = new Map((explanations || []).map((item) => [item.study_uid, item]));
    results.forEach((result) => {
      const box = el("div", "item-box");
      if (result.study_uid) box.setAttribute("data-study-uid", result.study_uid);
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", (result.modality ? result.modality + " · " : "") + (result.study_type || tr("ui_report_fallback", "Report"))));
      head.appendChild(badge(tr("ui_released", "released"), "ok"));
      box.appendChild(head);
      box.appendChild(el("div", "small-txt muted mt-6", trf("ui_released_at", "Released {at}", { at: result.released_at || "" }) + (result.signed_by ? " · " + result.signed_by : "")));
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
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_followups", "No follow-up appointments on file.")));
      return;
    }
    followups.forEach((item) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", statusText(item.followup_type || "followup")));
      head.appendChild(badge(statusText(item.status || "scheduled"), statusKind(item.status)));
      box.appendChild(head);
      box.appendChild(el("div", "small-txt mt-6", (item.channel ? statusText(item.channel) + " · " : "") + (item.scheduled_for || tr("ui_time_not_set", "time not set"))));
      if (item.summary) box.appendChild(el("div", "small-txt muted mt-6", item.summary));
      wrap.appendChild(box);
    });
  }

  function slotLabel(value) {
    return String(value || "").replace("T", " ").replace(":00:00Z", " UTC");
  }

  // One tap on the labelled button IS the patient's explicit confirmation.
  async function confirmSuggestedAppointment(requestUid, button) {
    if (!requestUid) return;
    if (button) button.disabled = true;
    try {
      const result = await api(`/api/portal/appointments/${encodeURIComponent(requestUid)}/confirm`, { method: "POST", body: JSON.stringify({}) });
      toast(result.message || tr("ui_appointment_confirmed", "Appointment confirmed."));
      await loadSummary();
      await renderSlotSuggestions();
    } catch (error) {
      toast(error.message, true);
      if (error.status === 409 && error.payload && error.payload.suggested_slot) {
        await loadSummary();
        await renderSlotSuggestions();
      }
      if (button) button.disabled = false;
    }
  }

  async function renderSlotSuggestions() {
    const box = $("portal-appt-suggestions");
    if (!box || !state.token) return;
    const dateVal = $("portal-appt-date") ? $("portal-appt-date").value : "";
    const windowVal = $("portal-appt-window") ? $("portal-appt-window").value : "any";
    const wrap = clear(box);
    wrap.appendChild(el("div", "small-txt muted", tr("ui_slot_loading", "Checking suggested appointment slots…")));
    try {
      const q = new URLSearchParams({ window: windowVal });
      if (dateVal) q.set("requested_for", dateVal);
      const result = await api("/api/portal/appointments/suggestions?" + q.toString());
      const slots = Array.isArray(result.suggested_slots) ? result.suggested_slots : [];
      const out = clear(box);
      if (!slots.length) {
        state.chosenSlot = "";
        out.appendChild(el("div", "small-txt muted", tr("ui_no_slots_available", "No suggested slots right now. Try another date or time window.")));
        return;
      }
      if (state.chosenSlot && !slots.some((s) => s.suggested_for === state.chosenSlot)) state.chosenSlot = "";
      out.appendChild(el("div", "small-txt muted", tr("ui_slots_not_booked", "Suggested slots (not booked until you confirm):")));
      const row = el("div", "chip-row");
      slots.forEach((slot) => {
        const selected = slot.suggested_for === state.chosenSlot;
        const chip = el("button", "chip" + (selected ? " selected" : ""), slotLabel(slot.suggested_for));
        chip.type = "button";
        chip.setAttribute("data-slot", slot.suggested_for);
        chip.setAttribute("aria-pressed", String(selected));
        chip.addEventListener("click", () => {
          state.chosenSlot = slot.suggested_for;
          row.querySelectorAll(".chip").forEach((node) => {
            const isSelected = node.getAttribute("data-slot") === state.chosenSlot;
            node.classList.toggle("selected", isSelected);
            node.setAttribute("aria-pressed", String(isSelected));
          });
          const hint = $("portal-appt-slot-hint");
          if (hint) hint.textContent = trf("ui_chosen_slot_hint", "Selected suggestion: {value} (not booked yet).", { value: slotLabel(state.chosenSlot) });
        });
        row.appendChild(chip);
      });
      out.appendChild(row);
      const hint = el("div", "small-txt muted mt-6", state.chosenSlot
        ? trf("ui_chosen_slot_hint", "Selected suggestion: {value} (not booked yet).", { value: slotLabel(state.chosenSlot) })
        : tr("ui_slot_availability_basis", result.availability_basis || "Availability checked against local scheduled slots; not a live EMR calendar."));
      hint.id = "portal-appt-slot-hint";
      hint.setAttribute("aria-live", "polite");
      out.appendChild(hint);
    } catch (error) {
      clear(box).appendChild(el("div", "small-txt muted", error.message || tr("ui_slots_unavailable", "Suggested slots are unavailable right now.")));
    }
  }

  function renderRequests(requests) {
    const wrap = clear($("portal-requests"));
    setText("portal-open-requests-val", requests.filter((req) => ["submitted", "acknowledged", "scheduled"].includes(req.status)).length);
    if (!requests.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_requests", "You have not sent any requests.")));
      return;
    }
    requests.forEach((req) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      const title = req.request_type === "refill"
        ? trf("ui_refill_prefix", "Refill: {medicine}", { medicine: req.medication_name || tr("ui_medicine_lowercase", "medicine") })
        : tr("ui_appointment_request", "Appointment request");
      head.appendChild(el("strong", "", title));
      head.appendChild(badge(statusText(req.status), statusKind(req.status)));
      box.appendChild(head);
      const bits = [];
      if (req.requested_for) bits.push(trf("ui_preferred_prefix", "Preferred: {value}", { value: req.requested_for }));
      if (req.preferred_window && req.preferred_window !== "any") bits.push(statusText(req.preferred_window));
      if (req.mode) bits.push(statusText(req.mode));
      if (req.created_at) bits.push(trf("ui_sent_prefix", "Sent {value}", { value: req.created_at }));
      if (bits.length) box.appendChild(el("div", "small-txt muted mt-6", bits.join(" · ")));
      if (req.suggested_for) {
        const windowPart = req.suggested_window && req.suggested_window !== "any" ? " · " + statusText(req.suggested_window) : "";
        box.appendChild(el("div", "small-txt mt-6", trf("ui_suggested_slot", "Suggested slot (not booked until you confirm): {value}", { value: slotLabel(req.suggested_for) + windowPart })));
      }
      if (req.confirmed_by_role && req.confirmed_at) {
        box.appendChild(el("div", "small-txt muted mt-6", trf("ui_slot_confirmed_by", "Confirmed by {role} at {value}", { role: statusText(req.confirmed_by_role), value: req.confirmed_at })));
      }
      if (req.reason) box.appendChild(el("div", "small-txt mt-6", req.reason));
      if (req.resolution_note) box.appendChild(el("div", "small-txt mt-6", trf("ui_care_team_prefix", "Care team: {value}", { value: req.resolution_note })));
      if (req.request_type === "appointment" && ["submitted", "acknowledged"].includes(req.status) && req.suggested_for) {
        const actions = el("div", "actions-row mt-6");
        const confirmBtn = el("button", "btn primary small", trf("ui_confirm_suggested_slot_btn", "Confirm {value}", { value: slotLabel(req.suggested_for) }));
        confirmBtn.type = "button";
        confirmBtn.setAttribute("data-confirm-slot", req.suggested_for);
        confirmBtn.setAttribute(
          "aria-label",
          trf("ui_confirm_suggested_slot_aria", "Confirm {value}: books this exact slot immediately", { value: slotLabel(req.suggested_for) })
        );
        confirmBtn.addEventListener("click", () => confirmSuggestedAppointment(req.request_uid, confirmBtn));
        actions.appendChild(confirmBtn);
        actions.appendChild(el("span", "small-txt muted", tr("ui_one_tap_confirm_note", "One tap books this exact slot.")));
        box.appendChild(actions);
      }
      wrap.appendChild(box);
    });
  }

  function renderEducation(items) {
    const wrap = clear($("portal-education"));
    if (!items.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_no_education", "Education cards are not available.")));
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
      option.textContent = tr("ui_no_active_medicine_option", "No active medicine available");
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
        ? trf("ui_consent_line", "Consent: {purpose} · version {version} · granted {granted}", {
            purpose: statusText(consent.purpose),
            version: consent.version || "",
            granted: consent.granted_at || "",
          })
        : tr("ui_consent_unavailable", "Consent information is not available.")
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

    if (summary.safety_notice) $("portal-safety").textContent = tr("portal_safety", summary.safety_notice);
    if (engagement) loadTrends();
    loadNutrition();
    if (summary.features && summary.features.caregiver_circle) loadCaregivers();
  }

  async function loadTrends() {
    const box = $("portal-trends-box");
    if (!box) return;
    try {
      const t = await api("/api/portal/trends");
      const parts = [
        trf("ui_trends_logs", "14d logs: {count}", { count: t.days_logged_14d }),
        t.avg_bp_sys ? trf("ui_trends_avg_bp", "Avg BP: {sys}/{dia} mmHg", { sys: t.avg_bp_sys, dia: t.avg_bp_dia || "—" }) : "",
        t.avg_glucose ? trf("ui_trends_avg_glucose", "Avg Sugar: {value} mg/dL", { value: t.avg_glucose }) : "",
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

  function renderNutrition(items) {
    const wrap = $("portal-nutrition-list");
    if (!wrap) return;
    clear(wrap);
    if (!items.length) {
      wrap.appendChild(el("div", "item-box muted", tr("ui_meal_photo_none", "No meal photos yet.")));
      return;
    }
    items.forEach((item) => {
      const box = el("div", "item-box");
      const head = el("div", "item-head");
      head.appendChild(el("strong", "", item.created_at || tr("ui_meal_photo_review", "Meal photo (for review)")));
      head.appendChild(badge(statusText(item.status || "stored_pending_review"), item.status === "reviewed" ? "ok" : "medium"));
      box.appendChild(head);
      if (item.notes) box.appendChild(el("div", "small-txt mt-6", item.notes));
      if (item.review_note) {
        box.appendChild(el("div", "small-txt mt-6", tr("ui_nutrition_review_note", "Care team review") + ": " + item.review_note));
      } else {
        box.appendChild(el("div", "small-txt muted mt-6", tr("ui_nutrition_awaiting_review", "Awaiting clinician/dietitian review")));
      }
      const view = el("button", "btn small mt-6", tr("ui_meal_photo_view", "View photo"));
      view.type = "button";
      const img = el("img", "nutrition-photo hidden");
      img.alt = tr("ui_meal_photo_review", "Meal photo (for review)");
      view.addEventListener("click", async () => {
        try {
          img.src = await fetchImageDataUrl("/api/portal/nutrition/analyses/" + encodeURIComponent(item.analysis_uid) + "/image");
          show(img, true);
        } catch (err) { toast(err.message, true); }
      });
      box.appendChild(view);
      box.appendChild(img);
      wrap.appendChild(box);
    });
  }

  async function loadNutrition() {
    const box = $("portal-nutrition-list");
    if (!box || !state.token) return;
    try {
      const res = await api("/api/portal/nutrition/analyses?limit=20");
      renderNutrition(res.analyses || []);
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
        signOut(error.status === 403 ? error.message : tr("ui_session_expired", "Your session expired. Please sign in again."));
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
      $("portal-login-error").textContent = tr("ui_login_required", "Access code and PIN are required.");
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
      await renderSlotSuggestions();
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
      toast(tr("ui_choose_symptom", "Choose at least one symptom or add a short note"), true);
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
      responseNode.textContent = result.response || tr("ui_checkin_default_response", "Your check-in was sent for review.");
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
      toast(trf("ui_checkin_sent", "Check-in sent for {urgency}", { urgency: statusText(result.urgency || "review") }));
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
      toast(tr("ui_no_medicine_to_request", "No active medicine is available to request"), true);
      return;
    }
    try {
      const result = await api("/api/portal/refills", {
        method: "POST",
        body: JSON.stringify({ order_uid: orderUid, note: $("portal-refill-note").value.trim() }),
      });
      resultNode.textContent = result.message || tr("ui_refill_default_response", "Your refill request was sent.");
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
      toast(tr("ui_choose_date_or_reason", "Choose a preferred date or describe what you need"), true);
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
          suggested_for: state.chosenSlot || undefined,
          use_credit: Boolean($("portal-appt-use-credit") && $("portal-appt-use-credit").checked),
        }),
      });
      resultNode.textContent = result.message || tr("ui_appt_default_response", "Your appointment request was sent.");
      show(resultNode, true);
      $("portal-appt-reason").value = "";
      state.chosenSlot = "";
      await loadSummary();
      await renderSlotSuggestions();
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
        if (state.token) { loadCaregivers(); loadNutrition(); }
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
    const nutritionForm = $("portal-nutrition-form");
    if (nutritionForm) {
      nutritionForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const out = $("portal-nutrition-result");
        show(out, false);
        const fileInput = $("portal-nutrition-file");
        const consent = $("portal-nutrition-consent");
        if (!fileInput.files || !fileInput.files[0]) { toast(tr("ui_meal_photo_file", "Meal photo (JPEG, PNG or WebP)"), true); return; }
        if (!consent.checked) { toast(tr("ui_meal_photo_consent", "Consent acknowledgement is required."), true); return; }
        const btn = nutritionForm.querySelector("button[type='submit']");
        if (btn) btn.disabled = true;
        try {
          const fd = new FormData();
          fd.append("image", fileInput.files[0]);
          fd.append("notes", $("portal-nutrition-notes").value.trim());
          fd.append("locale", state.lang || "en");
          fd.append("consent_ack", "true");
          await apiUpload("/api/portal/nutrition/analyses", fd);
          out.textContent = tr("ui_meal_photo_stored", "Meal photo stored for review.");
          show(out, true);
          fileInput.value = "";
          consent.checked = false;
          $("portal-nutrition-notes").value = "";
          await loadNutrition();
        } catch (err) {
          if (err.status === 401 || err.status === 403) {
            signOut(tr("ui_session_expired", "Your session expired. Please sign in again."));
          } else {
            toast(err.message, true);
          }
        } finally {
          if (btn) btn.disabled = false;
        }
      });
    }
    $("portal-checkin-form").addEventListener("submit", handleCheckin);
    $("portal-refill-form").addEventListener("submit", handleRefill);
    $("portal-appointment-form").addEventListener("submit", handleAppointment);
    ["portal-appt-date", "portal-appt-window"].forEach((id) => {
      const input = $(id);
      if (input) input.addEventListener("change", () => { state.chosenSlot = ""; renderSlotSuggestions(); });
    });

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
          out.textContent = res.urgent_notice || trf("ui_saved_vitals", "Saved vitals for {date}", { date: res.date });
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
          out.textContent = trf("ui_dispense_verified", "Verified: {medicine} ({dose}) — handover confirmed.", { medicine: res.medication_name, dose: res.dose });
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

    const buyCreditsBtn = $("portal-buy-credits");
    if (buyCreditsBtn) {
      buyCreditsBtn.addEventListener("click", async () => {
        try {
          const res = await api("/api/portal/topup", {
            method: "POST",
            body: { kind: "credits_3" },
          });
          const ord = res.order || {};
          if (ord.checkout_url) {
            window.location.assign(ord.checkout_url);
            return;
          }
          if (ord.provider_mode === "sandbox" && ord.order_uid) {
            const settled = await api("/api/portal/topup/" + encodeURIComponent(ord.order_uid) + "/confirm-sandbox", {
              method: "POST",
              body: {},
            });
            setText("portal-credits-val", settled.teleconsult_credits || 0);
            toast(tr("ui_credits_added", "3 Tele-Consult Credits added to your account."));
            await loadSummary();
          }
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
      await renderSlotSuggestions();
    } else {
      signInView("");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
