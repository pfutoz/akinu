(() => {
  const state = {
    settings: null,
    patients: [],
    currentPatient: null,
    currentVisits: [],
    currentVisit: null,
    editingPatientId: null,
    editingApptId: null,
    currentStep: 1,
    visitsOverviewMode: "date",
    visitsOverviewData: [],
    weekStartDate: null,
    appointments: [],
    masterTables: [],
    selectedMasterTable: null,
    mediaRecorder: null,
    recordedChunks: [],
    recordInterval: null,
    recordSeconds: 0,
    cameraStream: null,
  };

  const STATUS_LABELS = {
    draft: "下書き",
    analyzed: "AI整理済",
    edited: "手直し済",
    completed: "アドバイス完成",
  };

  const TAG_LABELS = {
    posture_front: "姿勢（正面）",
    posture_side: "姿勢（側面）",
    posture_back: "姿勢（背面）",
    before: "施術前",
    after: "施術後",
    other: "その他",
    voice: "音声録音",
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function showToast(message, isError = false) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 3800);
  }

  function showLoading(message = "処理しています...") {
    $("#loading-message").textContent = message;
    $("#loading-overlay").classList.remove("hidden");
  }

  function hideLoading() {
    $("#loading-overlay").classList.add("hidden");
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let detail = `エラー (${res.status})`;
      try {
        const data = await res.json();
        if (data.detail) detail = data.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      return res.json();
    }
    return res;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function calcAge(birthDate) {
    if (!birthDate) return "";
    const d = new Date(birthDate);
    if (Number.isNaN(d.getTime())) return "";
    const today = new Date();
    let age = today.getFullYear() - d.getFullYear();
    const m = today.getMonth() - d.getMonth();
    if (m < 0 || (m === 0 && today.getDate() < d.getDate())) age--;
    return age >= 0 ? `${age}歳` : "";
  }

  // ============================
  // 画面切り替え
  // ============================
  function switchView(viewId) {
    $$(".view").forEach((v) => v.classList.add("hidden"));
    $(`#${viewId}`).classList.remove("hidden");

    $$(".nav-item").forEach((n) => n.classList.remove("active"));
    const navMap = {
      "view-patients": "#nav-patients",
      "view-patient-detail": "#nav-patients",
      "view-patient-summary": "#nav-patients",
      "view-visit-editor": "#nav-patients",
      "view-visits-overview": "#nav-visits-overview",
      "view-appointments": "#nav-appointments",
      "view-master": "#nav-master",
      "view-settings": "#nav-settings",
    };
    const activeSel = navMap[viewId] || "#nav-patients";
    $(activeSel)?.classList.add("active");
  }

  function switchSettingsTab(tabKey) {
    $$(".settings-tabs .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.settingsTab === tabKey);
    });
    $$(".settings-tab-panel").forEach((p) => p.classList.add("hidden"));
    $(`#settings-panel-${tabKey}`)?.classList.remove("hidden");
  }

  function setStep(step) {
    state.currentStep = step;
    [1, 2, 3].forEach((n) => {
      $(`#step-panel-${n}`).classList.toggle("hidden", n !== step);
      $(`#step-pill-${n}`).classList.toggle("active", n === step);
    });
    if (step === 3) {
      renderAdviceSheet();
    }
  }

  // ============================
  // 設定ロード＆更新
  // ============================
  async function loadSettings() {
    const s = await apiFetch("/api/settings");
    state.settings = s;

    $("#sidebar-clinic-name").textContent = s.clinic_name || "AKINU整体院";
    const providerName = s.ai_provider === "openai" ? "ChatGPT" : "Gemini";
    const statusText = s.has_api_key
      ? `${providerName} 接続済`
      : `デモモード (${providerName}未設定)`;
    $("#ai-status-text").textContent = statusText;

    // 設定フォーム反映
    $$('input[name="ai_provider"]').forEach((r) => {
      r.checked = r.value === s.ai_provider;
    });
    $("#setting-gemini-model").value = s.gemini_model || "gemini-2.5-flash";
    $("#setting-openai-model").value = s.openai_model || "gpt-4o-mini";
    $("#setting-clinic-name").value = s.clinic_name || "";
    $("#setting-therapist-name").value = s.therapist_name || "";
    $("#setting-clinic-contact").value = s.clinic_contact || "";
    $("#setting-gemini-key").value = "";
    $("#setting-openai-key").value = "";

    $("#gemini-key-status").textContent = s.has_gemini_key
      ? `登録済 (${s.gemini_key_masked})`
      : "未登録";
    $("#openai-key-status").textContent = s.has_openai_key
      ? `登録済 (${s.openai_key_masked})`
      : "未登録";

    // Google カレンダー設定反映
    $("#master-gcal-id").value = s.gcal_calendar_id || "primary";
    $("#master-gcal-duration").value = s.gcal_default_duration_min || "60";
    $("#master-gcal-embed-url").value = s.gcal_embed_url || "";
    $("#master-gcal-auto-open").checked = (s.gcal_auto_open_on_create || "true") === "true";
    renderGcalEmbed();
  }

  async function saveGcalSettings() {
    const payload = {
      gcal_calendar_id: $("#master-gcal-id").value.trim() || "primary",
      gcal_default_duration_min: $("#master-gcal-duration").value || "60",
      gcal_embed_url: $("#master-gcal-embed-url").value.trim(),
      gcal_auto_open_on_create: $("#master-gcal-auto-open").checked ? "true" : "false",
    };
    await apiFetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    await loadSettings();
    showToast("Google カレンダー設定を保存しました。");
  }

  function renderGcalEmbed() {
    const url = (state.settings?.gcal_embed_url || "").trim();
    const wrap = $("#gcal-embed-wrap");
    const iframe = $("#gcal-embed-iframe");
    const desc = $("#gcal-embed-desc");
    if (!wrap || !iframe) return;
    if (url) {
      iframe.src = url;
      wrap.classList.remove("hidden");
      desc.textContent = "設定された Google カレンダーを表示しています。";
    } else {
      iframe.src = "";
      wrap.classList.add("hidden");
      desc.textContent =
        "「設定・バックアップ」の「Googleカレンダー連携」タブで埋め込み URL を設定すると、ここにカレンダー本体が表示されます。";
    }
  }

  async function saveSettings() {
    const provider = $('input[name="ai_provider"]:checked')?.value || "gemini";
    const payload = {
      ai_provider: provider,
      gemini_model: $("#setting-gemini-model").value,
      openai_model: $("#setting-openai-model").value,
      clinic_name: $("#setting-clinic-name").value.trim(),
      therapist_name: $("#setting-therapist-name").value.trim(),
      clinic_contact: $("#setting-clinic-contact").value.trim(),
    };
    const gKey = $("#setting-gemini-key").value.trim();
    const oKey = $("#setting-openai-key").value.trim();
    if (gKey) payload.gemini_api_key = gKey;
    if (oKey) payload.openai_api_key = oKey;

    await apiFetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    await loadSettings();
    showToast("設定を保存しました。");
  }

  // ============================
  // 患者一覧・詳細
  // ============================
  async function loadPatients(query = "") {
    const url = query ? `/api/patients?q=${encodeURIComponent(query)}` : "/api/patients";
    state.patients = await apiFetch(url);
    renderPatientsList();
  }

  function renderPatientsList() {
    const container = $("#patients-list");
    if (!state.patients.length) {
      container.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <p>まだ患者が登録されていません。</p>
          <p>右上の「＋ 新規患者登録」または「サンプル患者を追加」から始めてください。</p>
        </div>
      `;
      return;
    }
    container.innerHTML = state.patients
      .map((p) => {
        const age = calcAge(p.birth_date);
        const sub = [p.kana, age, p.gender].filter(Boolean).join(" / ");
        return `
          <div class="patient-card" data-patient-id="${p.id}">
            <div class="patient-card-top">
              <span class="badge badge-code">${escapeHtml(p.patient_code)}</span>
              <span style="font-size:12px;color:var(--text-muted)">施術 ${p.visit_count || 0}回</span>
            </div>
            <div class="patient-card-name">${escapeHtml(p.name)}</div>
            <div class="patient-card-kana">${escapeHtml(sub || "情報未登録")}</div>
            <div class="patient-card-complaint">
              <strong>主訴:</strong> ${escapeHtml(p.chief_complaint || "未記入")}
            </div>
            <div class="patient-card-footer">
              <span>初回: ${escapeHtml(p.first_visit_date || "-")}</span>
              <span>最終: ${escapeHtml(p.last_visit_date || "まだなし")}</span>
            </div>
          </div>
        `;
      })
      .join("");

    container.querySelectorAll(".patient-card").forEach((card) => {
      card.addEventListener("click", () => openPatientDetail(Number(card.dataset.patientId)));
    });
  }

  async function openPatientDetail(patientId) {
    const data = await apiFetch(`/api/patients/${patientId}`);
    state.currentPatient = data.patient;
    state.currentVisits = data.visits;

    const p = data.patient;
    const age = calcAge(p.birth_date);
    $("#detail-patient-code").textContent = p.patient_code;
    $("#detail-patient-name").textContent = p.name;
    $("#detail-patient-meta").textContent = [
      p.kana,
      age ? `${age} (${p.birth_date})` : p.birth_date,
      p.gender,
      p.phone ? `TEL: ${p.phone}` : "",
      p.first_visit_date ? `初回来院: ${p.first_visit_date}` : "",
    ]
      .filter(Boolean)
      .join("  |  ");

    $("#detail-chief-complaint").textContent = p.chief_complaint || "未記入";
    $("#detail-medical-history").textContent = p.medical_history || "特記事項なし";
    $("#detail-precautions").textContent = p.precautions || "特記事項なし";

    renderVisitsTimeline();
    switchView("view-patient-detail");
  }

  function renderVisitsTimeline() {
    const list = $("#visits-timeline");
    if (!state.currentVisits.length) {
      list.innerHTML = `
        <div class="empty-state">
          まだ施術記録がありません。「＋ 新しい施術を記録する」から音声・写真を取り込んで始めてみましょう。
        </div>
      `;
      return;
    }

    list.innerHTML = state.currentVisits
      .map((v) => {
        const statusLabel = STATUS_LABELS[v.status] || v.status;
        return `
          <div class="visit-item-card" data-visit-id="${v.id}">
            <div class="visit-item-top">
              <div>
                <span class="visit-date-title"><svg class="ico ico-sm"><use href="#ico-calendar"></use></svg> ${escapeHtml(v.visit_date)}</span>
                <span class="badge badge-status-${escapeHtml(v.status)}" style="margin-left:8px;">${escapeHtml(statusLabel)}</span>
              </div>
              <div style="font-size:12px;color:var(--text-muted)">
                <svg class="ico ico-sm"><use href="#ico-mic"></use></svg> 音声 ${v.audio_count || 0}件 / <svg class="ico ico-sm"><use href="#ico-camera"></use></svg> 写真 ${v.photo_count || 0}枚
              </div>
            </div>
            <div class="visit-item-body">
              <div><strong>症状:</strong> ${escapeHtml(v.symptoms || v.raw_memo || "未整理")}</div>
              <div><strong>施術:</strong> ${escapeHtml(v.treatment || "-")}</div>
              <div><strong>施術後:</strong> ${escapeHtml(v.after_condition || "-")}</div>
            </div>
          </div>
        `;
      })
      .join("");

    list.querySelectorAll(".visit-item-card").forEach((el) => {
      el.addEventListener("click", () => openVisitEditor(Number(el.dataset.visitId)));
    });
  }

  // ============================
  // 患者サマリー画面（初診時主訴・主訴変遷・経過）
  // ============================
  function formatJpMonthDay(ymd) {
    if (!ymd || !ymd.includes("-")) return ymd || "";
    const parts = ymd.split("-");
    return `${Number(parts[1])}月${Number(parts[2])}日`;
  }

  async function openPatientSummary(patientId) {
    const data = await apiFetch(`/api/patients/${patientId}/summary`);
    state.currentPatient = data.patient;
    const p = data.patient;
    const st = data.stats;
    const age = calcAge(p.birth_date);

    $("#summary-patient-code").textContent = p.patient_code;
    $("#summary-patient-name").textContent = `${p.name} 様の患者サマリー`;
    $("#summary-patient-meta").textContent = [
      p.kana,
      age ? `${age} (${p.birth_date})` : p.birth_date,
      p.gender,
      p.phone ? `TEL: ${p.phone}` : "",
    ]
      .filter(Boolean)
      .join("  |  ");

    $("#summary-kpi-first").textContent = p.first_visit_date || "-";
    $("#summary-kpi-visits").textContent = `${st.visit_count} 回`;
    $("#summary-kpi-active").textContent = `${st.active_complaints} 件`;
    $("#summary-kpi-resolved").textContent = `${st.resolved_complaints} 件`;

    $("#summary-initial-complaint").textContent = p.chief_complaint || "未登録";
    $("#summary-medical-history").textContent = p.medical_history || "特記事項なし";
    $("#summary-precautions").textContent = p.precautions || "特記事項なし";

    renderSummaryComplaints(data.complaints || []);
    renderSummaryVisitsTable(data.visits || []);

    $("#add-complaint-form").classList.add("hidden");
    switchView("view-patient-summary");
  }

  function renderSummaryComplaints(complaints) {
    const active = complaints.filter((c) => c.status === "active");
    const resolved = complaints.filter((c) => c.status === "resolved");
    const today = formatDateYMD(new Date());

    const activeEl = $("#summary-active-complaints");
    activeEl.innerHTML = active.length
      ? active
          .map(
            (c) => `
          <div class="complaint-item">
            <div class="complaint-item-top">
              <div class="complaint-title">${escapeHtml(c.title)}</div>
              ${c.is_initial ? `<span class="badge badge-code">初診時</span>` : ""}
            </div>
            <div class="complaint-meta">
              確認日: ${escapeHtml(c.started_date)} 〜 継続中${c.note ? ` ／ ${escapeHtml(c.note)}` : ""}
            </div>
            <div class="complaint-actions">
              <input type="date" class="input-sm" value="${today}" data-resolve-date="${c.id}" />
              <button class="btn btn-primary btn-sm" data-resolve-complaint="${c.id}">解消済にする</button>
              <button class="btn-link danger" data-del-complaint="${c.id}">削除</button>
            </div>
          </div>
        `
          )
          .join("")
      : `<div class="hint-text">現在継続中の主訴はありません。</div>`;

    const resolvedEl = $("#summary-resolved-complaints");
    resolvedEl.innerHTML = resolved.length
      ? resolved
          .map(
            (c) => `
          <div class="complaint-item resolved">
            <div class="complaint-item-top">
              <div class="complaint-title">${escapeHtml(c.title)}</div>
              ${c.is_initial ? `<span class="badge badge-code">初診時</span>` : ""}
            </div>
            <div class="complaint-resolved-tag">
              ${escapeHtml(formatJpMonthDay(c.resolved_date))} 解消（${escapeHtml(c.resolved_date)}）
            </div>
            <div class="complaint-meta">
              確認日: ${escapeHtml(c.started_date)}${c.note ? ` ／ ${escapeHtml(c.note)}` : ""}
            </div>
            <div class="complaint-actions">
              <button class="btn btn-secondary btn-sm" data-reopen-complaint="${c.id}">継続中に戻す</button>
              <button class="btn-link danger" data-del-complaint="${c.id}">削除</button>
            </div>
          </div>
        `
          )
          .join("")
      : `<div class="hint-text">まだ解消済みの主訴はありません。</div>`;

    $$("[data-resolve-complaint]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cid = btn.dataset.resolveComplaint;
        const rDate = $(`[data-resolve-date="${cid}"]`)?.value || today;
        await apiFetch(`/api/complaints/${cid}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "resolved", resolved_date: rDate }),
        });
        showToast(`${formatJpMonthDay(rDate)} 解消として記録しました。`);
        await openPatientSummary(state.currentPatient.id);
      });
    });

    $$("[data-reopen-complaint]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/api/complaints/${btn.dataset.reopenComplaint}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "active", resolved_date: "" }),
        });
        showToast("継続中の主訴に戻しました。");
        await openPatientSummary(state.currentPatient.id);
      });
    });

    $$("[data-del-complaint]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("この主訴レコードを削除しますか？")) return;
        await apiFetch(`/api/complaints/${btn.dataset.delComplaint}`, { method: "DELETE" });
        showToast("主訴を削除しました。");
        await openPatientSummary(state.currentPatient.id);
      });
    });
  }

  function renderSummaryVisitsTable(visits) {
    const tbody = $("#summary-visits-table tbody");
    if (!visits.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:20px;">まだ施術記録がありません</td></tr>`;
      return;
    }
    tbody.innerHTML = visits
      .map(
        (v) => `
        <tr class="summary-visit-row" data-summary-visit="${v.id}">
          <td><strong>${escapeHtml(v.visit_date)}</strong></td>
          <td><span class="badge badge-status-${escapeHtml(v.status)}">${escapeHtml(STATUS_LABELS[v.status] || v.status)}</span></td>
          <td title="${escapeHtml(v.symptoms || v.raw_memo || "")}">${escapeHtml(v.symptoms || v.raw_memo || "-")}</td>
          <td title="${escapeHtml(v.treatment || "")}">${escapeHtml(v.treatment || "-")}</td>
          <td title="${escapeHtml(v.after_condition || "")}">${escapeHtml(v.after_condition || "-")}</td>
        </tr>
      `
      )
      .join("");

    tbody.querySelectorAll("[data-summary-visit]").forEach((tr) => {
      tr.addEventListener("click", () => openVisitEditor(Number(tr.dataset.summaryVisit)));
    });
  }

  // ============================
  // 患者モーダル
  // ============================
  function openPatientModal(patient = null) {
    state.editingPatientId = patient ? patient.id : null;
    $("#patient-modal-title").textContent = patient ? "患者情報を編集" : "新規患者登録";
    $("#pf-code").value = patient?.patient_code || "";
    $("#pf-name").value = patient?.name || "";
    $("#pf-kana").value = patient?.kana || "";
    $("#pf-gender").value = patient?.gender || "";
    $("#pf-birth").value = patient?.birth_date || "";
    $("#pf-phone").value = patient?.phone || "";
    $("#pf-first-visit").value = patient?.first_visit_date || new Date().toISOString().slice(0, 10);
    $("#pf-chief").value = patient?.chief_complaint || "";
    $("#pf-history").value = patient?.medical_history || "";
    $("#pf-precautions").value = patient?.precautions || "";
    $("#patient-modal").classList.remove("hidden");
  }

  function closePatientModal() {
    $("#patient-modal").classList.add("hidden");
  }

  async function submitPatientForm(e) {
    e.preventDefault();
    const payload = {
      patient_code: $("#pf-code").value.trim() || null,
      name: $("#pf-name").value.trim(),
      kana: $("#pf-kana").value.trim(),
      gender: $("#pf-gender").value,
      birth_date: $("#pf-birth").value,
      phone: $("#pf-phone").value.trim(),
      first_visit_date: $("#pf-first-visit").value,
      chief_complaint: $("#pf-chief").value.trim(),
      medical_history: $("#pf-history").value.trim(),
      precautions: $("#pf-precautions").value.trim(),
    };

    try {
      if (state.editingPatientId) {
        await apiFetch(`/api/patients/${state.editingPatientId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closePatientModal();
        showToast("患者情報を更新しました。");
        await openPatientDetail(state.editingPatientId);
      } else {
        const created = await apiFetch("/api/patients", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closePatientModal();
        showToast("新しい患者を登録しました。");
        await openPatientDetail(created.id);
      }
      await loadPatients($("#patient-search-input").value);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // ============================
  // 施術記録エディタ（3ステップ）
  // ============================
  async function createNewVisitAndOpen() {
    if (!state.currentPatient) return;
    const visit = await apiFetch(`/api/patients/${state.currentPatient.id}/visits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ visit_date: new Date().toISOString().slice(0, 10) }),
    });
    await openVisitEditor(visit.id);
  }

  async function openVisitEditor(visitId) {
    const visit = await apiFetch(`/api/visits/${visitId}`);
    state.currentVisit = visit;
    if (visit.patient) state.currentPatient = visit.patient;

    $("#editor-patient-label").textContent = `${visit.patient?.name || ""} 様 (${visit.patient?.patient_code || ""})`;
    $("#visit-date-input").value = visit.visit_date || new Date().toISOString().slice(0, 10);
    $("#visit-raw-memo").value = visit.raw_memo || "";

    fillStep2Fields(visit);
    renderVisitMedia();

    $("#ai-analyze-banner").classList.add("hidden");
    $("#ai-advice-banner").classList.add("hidden");

    switchView("view-visit-editor");
    if (visit.advice) {
      setStep(3);
    } else if (visit.status === "analyzed" || visit.status === "edited") {
      setStep(2);
    } else {
      setStep(1);
    }
  }

  function fillStep2Fields(visit) {
    $("#edit-transcript").value = visit.transcript || "";
    $("#edit-symptoms").value = visit.symptoms || "";
    $("#edit-posture").value = visit.posture_findings || "";
    $("#edit-before").value = visit.before_condition || "";
    $("#edit-treatment").value = visit.treatment || "";
    $("#edit-after").value = visit.after_condition || "";
    $("#edit-notes").value = visit.therapist_notes || "";
  }

  function collectStep2Payload() {
    return {
      visit_date: $("#visit-date-input").value,
      raw_memo: $("#visit-raw-memo").value,
      transcript: $("#edit-transcript").value,
      symptoms: $("#edit-symptoms").value,
      posture_findings: $("#edit-posture").value,
      before_condition: $("#edit-before").value,
      treatment: $("#edit-treatment").value,
      after_condition: $("#edit-after").value,
      therapist_notes: $("#edit-notes").value,
    };
  }

  function renderVisitMedia() {
    const media = state.currentVisit?.media || [];
    const audios = media.filter((m) => m.media_type === "audio");
    const photos = media.filter((m) => m.media_type === "photo");

    const audioList = $("#audio-list");
    if (!audios.length) {
      audioList.innerHTML = `<div class="hint-text">まだ音声は登録されていません。</div>`;
    } else {
      audioList.innerHTML = audios
        .map(
          (a) => `
          <div class="audio-item">
            <audio controls src="${a.url}"></audio>
            <button class="btn btn-danger-outline btn-sm" data-del-media="${a.id}">削除</button>
          </div>
        `
        )
        .join("");
    }

    const photoGallery = $("#photo-gallery");
    if (!photos.length) {
      photoGallery.innerHTML = `<div class="hint-text" style="grid-column:1/-1;">まだ写真は登録されていません。</div>`;
    } else {
      photoGallery.innerHTML = photos
        .map(
          (p) => `
          <div class="photo-card">
            <img src="${p.url}" alt="${escapeHtml(p.tag)}" />
            <div class="photo-card-footer">
              <span>${escapeHtml(TAG_LABELS[p.tag] || p.tag)}</span>
              <button class="btn-link danger" data-del-media="${p.id}">削除</button>
            </div>
          </div>
        `
        )
        .join("");
    }

    $$("[data-del-media]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("このファイルを削除しますか？")) return;
        try {
          await apiFetch(`/api/media/${btn.dataset.delMedia}`, { method: "DELETE" });
          const refreshed = await apiFetch(`/api/visits/${state.currentVisit.id}`);
          state.currentVisit = refreshed;
          renderVisitMedia();
          showToast("ファイルを削除しました。");
        } catch (err) {
          showToast(err.message, true);
        }
      });
    });
  }

  async function uploadMediaFile(file, mediaType, tag) {
    if (!state.currentVisit) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("media_type", mediaType);
    fd.append("tag", tag);

    await apiFetch(`/api/visits/${state.currentVisit.id}/media`, {
      method: "POST",
      body: fd,
    });
    state.currentVisit = await apiFetch(`/api/visits/${state.currentVisit.id}`);
    renderVisitMedia();
  }

  // ============================
  // ブラウザ音声録音（Chrome/Edge + Mac Safari 両対応）
  // ============================
  async function toggleRecording() {
    const btn = $("#btn-record-toggle");
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      state.mediaRecorder.stop();
      btn.textContent = "● マイク録音を開始";
      btn.classList.remove("recording");
      clearInterval(state.recordInterval);
      $("#record-timer").classList.add("hidden");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const candidates = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/mp4",
        "audio/ogg;codecs=opus",
      ];
      let chosenMime = "";
      if (window.MediaRecorder && MediaRecorder.isTypeSupported) {
        chosenMime = candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "";
      }

      const recorder = chosenMime
        ? new MediaRecorder(stream, { mimeType: chosenMime })
        : new MediaRecorder(stream);

      state.recordedChunks = [];
      state.mediaRecorder = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) state.recordedChunks.push(ev.data);
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const mime = recorder.mimeType || chosenMime || "audio/webm";
        const ext = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
        const blob = new Blob(state.recordedChunks, { type: mime });
        const file = new File([blob], `voice_${Date.now()}.${ext}`, { type: mime });
        try {
          showLoading("録音音声を保存しています...");
          await uploadMediaFile(file, "audio", "voice");
          showToast("録音音声を保存しました。");
        } catch (err) {
          showToast(err.message, true);
        } finally {
          hideLoading();
        }
      };

      recorder.start();
      state.recordSeconds = 0;
      $("#record-timer").textContent = "00:00";
      $("#record-timer").classList.remove("hidden");
      state.recordInterval = setInterval(() => {
        state.recordSeconds++;
        const mm = String(Math.floor(state.recordSeconds / 60)).padStart(2, "0");
        const ss = String(state.recordSeconds % 60).padStart(2, "0");
        $("#record-timer").textContent = `${mm}:${ss}`;
      }, 1000);

      btn.textContent = "■ 録音を停止して保存";
      btn.classList.add("recording");
    } catch (err) {
      showToast("マイクの使用が許可されていないか、マイクが見つかりません。", true);
    }
  }

  // ============================
  // Webカメラ撮影
  // ============================
  async function openCameraModal() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      state.cameraStream = stream;
      $("#camera-video").srcObject = stream;
      $("#camera-modal").classList.remove("hidden");
    } catch (err) {
      showToast("カメラを起動できませんでした。写真ファイル選択をご利用ください。", true);
    }
  }

  function closeCameraModal() {
    if (state.cameraStream) {
      state.cameraStream.getTracks().forEach((t) => t.stop());
      state.cameraStream = null;
    }
    $("#camera-modal").classList.add("hidden");
  }

  async function captureCameraPhoto() {
    const video = $("#camera-video");
    const canvas = $("#camera-canvas");
    canvas.width = video.videoWidth || 1280;
    canvas.height = video.videoHeight || 720;
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);

    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    if (!blob) return;
    const tag = $("#photo-tag-select").value;
    const file = new File([blob], `camera_${Date.now()}.jpg`, { type: "image/jpeg" });
    closeCameraModal();
    try {
      showLoading("撮影した写真を保存しています...");
      await uploadMediaFile(file, "photo", tag);
      showToast("写真を保存しました。");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      hideLoading();
    }
  }

  // ============================
  // AI実行（Step 1 -> 2, Step 2 -> 3）
  // ============================
  async function runAIAnalyze() {
    if (!state.currentVisit) return;
    try {
      const providerLabel = state.settings?.ai_provider === "openai" ? "ChatGPT" : "Gemini";
      showLoading(`${providerLabel} が音声と写真を解析して現状を整理しています...`);
      const res = await apiFetch(`/api/visits/${state.currentVisit.id}/ai-analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          visit_date: $("#visit-date-input").value,
          raw_memo: $("#visit-raw-memo").value,
        }),
      });
      state.currentVisit = res.visit;
      fillStep2Fields(res.visit);
      const banner = $("#ai-analyze-banner");
      banner.textContent = res.message;
      banner.classList.remove("hidden");
      setStep(2);
      showToast("AIによる現状整理が完了しました。内容を確認・手直ししてください。");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      hideLoading();
    }
  }

  async function runAIAdvice() {
    if (!state.currentVisit) return;
    try {
      const providerLabel = state.settings?.ai_provider === "openai" ? "ChatGPT" : "Gemini";
      showLoading(`${providerLabel} が手直し後の内容から最終アドバイス表を作成しています...`);
      const res = await apiFetch(`/api/visits/${state.currentVisit.id}/ai-advice`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectStep2Payload()),
      });
      state.currentVisit = res.visit;
      const banner = $("#ai-advice-banner");
      banner.textContent = res.message;
      banner.classList.remove("hidden");
      setStep(3);
      showToast("最終アドバイス表を作成しました！");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      hideLoading();
    }
  }

  // ============================
  // Step 3: アドバイス表描画＆編集保存＆コピー
  // ============================
  function renderAdviceSheet() {
    const v = state.currentVisit;
    if (!v) return;
    const s = state.settings || {};
    const advice = v.advice || {
      title: "本日のお身体チェック＆セルフケアアドバイス",
      current_state_summary: "まだアドバイス表が生成されていません。Step 2 の「最終アドバイス表をAI作成」を押してください。",
      treatment_summary: "",
      self_care_items: [],
      daily_precautions: [],
      next_visit_guideline: "",
      closing_message: "",
    };

    $("#sheet-clinic-name").textContent = s.clinic_name || "整体院";
    $("#sheet-title").textContent = advice.title || "本日のお身体チェック＆セルフケアアドバイス";
    $("#sheet-patient-name").textContent = state.currentPatient?.name || "";
    $("#sheet-visit-date").textContent = `施術日: ${v.visit_date || ""}`;

    $("#sheet-current-state").textContent = advice.current_state_summary || "";
    $("#sheet-treatment-summary").textContent = advice.treatment_summary || "";
    $("#sheet-next-visit").textContent = advice.next_visit_guideline || "";
    $("#sheet-closing-message").textContent = advice.closing_message || "";

    const footerParts = [s.clinic_name, s.therapist_name ? `担当: ${s.therapist_name}` : "", s.clinic_contact].filter(Boolean);
    $("#sheet-clinic-footer").textContent = footerParts.join("  |  ");

    // セルフケア
    const scList = $("#sheet-selfcare-list");
    const items = advice.self_care_items || [];
    scList.innerHTML = items.length
      ? items
          .map(
            (item, idx) => `
          <div class="selfcare-card" data-sc-idx="${idx}">
            <div class="selfcare-title" contenteditable="true">${escapeHtml(item.title)}</div>
            <div class="selfcare-steps" contenteditable="true">${escapeHtml(item.steps)}</div>
            <div class="selfcare-freq" contenteditable="true">目安: ${escapeHtml(item.frequency)}</div>
          </div>
        `
          )
          .join("")
      : `<div class="hint-text">セルフケア項目はありません。</div>`;

    // 日常生活の注意点
    const precList = $("#sheet-precautions-list");
    const precs = advice.daily_precautions || [];
    precList.innerHTML = precs.length
      ? precs.map((p) => `<li contenteditable="true">${escapeHtml(p)}</li>`).join("")
      : `<li contenteditable="true">無理のない範囲でお過ごしください。</li>`;

    // 写真セクション
    const photos = (v.media || []).filter((m) => m.media_type === "photo");
    const showPhotos = $("#toggle-print-photos").checked && photos.length > 0;
    $("#sheet-photos-section").classList.toggle("hidden", !showPhotos);
    if (showPhotos) {
      $("#sheet-photos-grid").innerHTML = photos
        .slice(0, 4)
        .map(
          (p) => `
          <div class="sheet-photo-box">
            <img src="${p.url}" alt="${escapeHtml(p.tag)}" />
            <div class="sheet-photo-caption">${escapeHtml(TAG_LABELS[p.tag] || p.tag)}</div>
          </div>
        `
        )
        .join("");
    }
  }

  function collectEditedAdviceFromSheet() {
    const self_care_items = $$("#sheet-selfcare-list .selfcare-card").map((card) => ({
      title: card.querySelector(".selfcare-title")?.textContent.trim() || "",
      steps: card.querySelector(".selfcare-steps")?.textContent.trim() || "",
      frequency: (card.querySelector(".selfcare-freq")?.textContent.trim() || "").replace(/^目安:\s*/, ""),
    }));
    const daily_precautions = $$("#sheet-precautions-list li")
      .map((li) => li.textContent.trim())
      .filter(Boolean);

    return {
      title: $("#sheet-title").textContent.trim(),
      current_state_summary: $("#sheet-current-state").textContent.trim(),
      treatment_summary: $("#sheet-treatment-summary").textContent.trim(),
      self_care_items,
      daily_precautions,
      next_visit_guideline: $("#sheet-next-visit").textContent.trim(),
      closing_message: $("#sheet-closing-message").textContent.trim(),
    };
  }

  async function saveAdviceEdits() {
    if (!state.currentVisit) return;
    const advice = collectEditedAdviceFromSheet();
    state.currentVisit = await apiFetch(`/api/visits/${state.currentVisit.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ advice, status: "completed" }),
    });
    showToast("アドバイス表の微調整を保存しました。");
  }

  async function copyAdviceText() {
    const a = collectEditedAdviceFromSheet();
    const s = state.settings || {};
    const lines = [
      `【${a.title}】`,
      `${state.currentPatient?.name || ""} 様（${state.currentVisit?.visit_date || ""}）`,
      "",
      "■ 本日のお身体の状態",
      a.current_state_summary,
      "",
      "■ 本日の施術ポイントと変化",
      a.treatment_summary,
      "",
      "■ ご自宅でできるおすすめセルフケア",
      ...a.self_care_items.map((item, i) => `${i + 1}. ${item.title}（目安: ${item.frequency}）\n   ${item.steps}`),
      "",
      "■ 日常生活で気をつけたいポイント",
      ...a.daily_precautions.map((p) => `・${p}`),
      "",
      "■ 次回来院の目安",
      a.next_visit_guideline,
      "",
      a.closing_message,
      s.clinic_name ? `— ${s.clinic_name} ${s.clinic_contact || ""}` : "",
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      showToast("アドバイス表の文章をコピーしました（LINEやメールに貼り付けできます）。");
    } catch (_) {
      showToast("クリップボードへのコピーに失敗しました。", true);
    }
  }

  // ============================
  // 施術一覧（日別・患者別）
  // ============================
  async function loadVisitsOverview() {
    const params = new URLSearchParams();
    const q = $("#vo-search").value.trim();
    const df = $("#vo-date-from").value;
    const dt = $("#vo-date-to").value;
    const st = $("#vo-status").value;
    if (q) params.set("q", q);
    if (df) params.set("date_from", df);
    if (dt) params.set("date_to", dt);
    if (st) params.set("status", st);

    state.visitsOverviewData = await apiFetch(`/api/visits?${params.toString()}`);
    renderVisitsOverview();
  }

  function renderVisitsOverview() {
    const container = $("#visits-overview-container");
    const rows = state.visitsOverviewData || [];
    if (!rows.length) {
      container.innerHTML = `<div class="empty-state">条件に一致する施術記録がありません。</div>`;
      return;
    }

    const groups = new Map();
    if (state.visitsOverviewMode === "date") {
      for (const r of rows) {
        const key = r.visit_date || "日付未設定";
        if (!groups.has(key)) groups.set(key, { title: key, items: [] });
        groups.get(key).items.push(r);
      }
    } else {
      for (const r of rows) {
        const key = String(r.patient_id);
        const title = `${r.patient_name} 様（${r.patient_code || ""}）`;
        if (!groups.has(key)) groups.set(key, { title, items: [] });
        groups.get(key).items.push(r);
      }
    }

    container.innerHTML = Array.from(groups.values())
      .map((g) => {
        const rowsHtml = g.items
          .map((v) => {
            const label = STATUS_LABELS[v.status] || v.status;
            const col1 =
              state.visitsOverviewMode === "date"
                ? `<strong>${escapeHtml(v.patient_name)} 様</strong> <span style="color:var(--text-muted);font-size:12px;">(${escapeHtml(v.patient_code || "")})</span>`
                : `<strong>${escapeHtml(v.visit_date)}</strong>`;
            return `
              <div class="group-row" data-open-visit="${v.id}">
                <div>${col1}</div>
                <div><span class="badge badge-status-${escapeHtml(v.status)}">${escapeHtml(label)}</span></div>
                <div>${escapeHtml(v.symptoms || v.treatment || v.raw_memo || "（未記入）")}</div>
                <div style="font-size:12px;color:var(--text-muted);text-align:right;">
                  音声 ${v.audio_count || 0} / 写真 ${v.photo_count || 0}
                </div>
              </div>
            `;
          })
          .join("");
        return `
          <div class="group-card">
            <div class="group-header">
              <span>${escapeHtml(g.title)}</span>
              <span style="font-size:12px;">${g.items.length} 件</span>
            </div>
            <div class="group-rows">${rowsHtml}</div>
          </div>
        `;
      })
      .join("");

    container.querySelectorAll("[data-open-visit]").forEach((el) => {
      el.addEventListener("click", () => openVisitEditor(Number(el.dataset.openVisit)));
    });
  }

  // ============================
  // 予約管理（Googleカレンダー連携・基本1時間）
  // ============================
  function getMonday(d) {
    const dt = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const day = dt.getDay();
    const diff = day === 0 ? -6 : 1 - day;
    dt.setDate(dt.getDate() + diff);
    return dt;
  }

  function formatDateYMD(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function addMinutesToTime(hhmm, minutes) {
    if (!hhmm || !hhmm.includes(":")) return "11:00";
    const [h, m] = hhmm.split(":").map(Number);
    const total = h * 60 + m + Number(minutes || 60);
    const eh = String(Math.floor(total / 60) % 24).padStart(2, "0");
    const em = String(total % 60).padStart(2, "0");
    return `${eh}:${em}`;
  }

  async function loadAppointmentsWeek() {
    if (!state.weekStartDate) state.weekStartDate = getMonday(new Date());
    const start = new Date(state.weekStartDate);
    const end = new Date(start);
    end.setDate(end.getDate() + 6);

    const df = formatDateYMD(start);
    const dt = formatDateYMD(end);
    $("#week-range-label").textContent = `${df} 〜 ${dt}`;

    state.appointments = await apiFetch(`/api/appointments?date_from=${df}&date_to=${dt}`);
    renderWeekBoard(start);
    renderGcalEmbed();
  }

  function renderWeekBoard(weekStart) {
    const board = $("#week-board");
    const dayNames = ["月", "火", "水", "木", "金", "土", "日"];
    const todayStr = formatDateYMD(new Date());

    const colsHtml = [];
    for (let i = 0; i < 7; i++) {
      const d = new Date(weekStart);
      d.setDate(d.getDate() + i);
      const ymd = formatDateYMD(d);
      const isToday = ymd === todayStr;
      const dayAppts = state.appointments.filter((a) => a.visit_date === ymd);

      const cardsHtml = dayAppts.length
        ? dayAppts
            .map(
              (a) => `
            <div class="appt-card status-${escapeHtml(a.status)}">
              <div class="appt-time">${escapeHtml(a.start_time)} - ${escapeHtml(a.end_time)} (${a.duration_minutes}分)</div>
              <div class="appt-name">${escapeHtml(a.patient_name)} 様</div>
              <div class="appt-menu">${escapeHtml(a.menu || "")}</div>
              <div class="appt-actions">
                <a class="appt-mini-btn primary" href="${escapeHtml(a.google_calendar_url)}" target="_blank" rel="noopener">Google登録</a>
                ${
                  a.patient_id
                    ? `<button class="appt-mini-btn" data-start-visit="${a.id}">施術開始</button>`
                    : ""
                }
                <button class="appt-mini-btn" data-edit-appt="${a.id}">編集</button>
                <button class="appt-mini-btn" data-del-appt="${a.id}">削除</button>
              </div>
            </div>
          `
            )
            .join("")
        : `<div class="hint-text" style="text-align:center;margin-top:20px;">予約なし</div>`;

      colsHtml.push(`
        <div class="day-column ${isToday ? "today" : ""}">
          <div class="day-col-header">
            <span>${d.getMonth() + 1}/${d.getDate()} (${dayNames[i]})</span>
            <button class="appt-mini-btn" data-add-appt-date="${ymd}" title="この日に予約追加">＋</button>
          </div>
          <div class="day-col-body">${cardsHtml}</div>
        </div>
      `);
    }

    board.innerHTML = colsHtml.join("");

    board.querySelectorAll("[data-add-appt-date]").forEach((btn) => {
      btn.addEventListener("click", () => openApptModal(null, btn.dataset.addApptDate));
    });
    board.querySelectorAll("[data-edit-appt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const appt = state.appointments.find((a) => a.id === Number(btn.dataset.editAppt));
        if (appt) openApptModal(appt);
      });
    });
    board.querySelectorAll("[data-del-appt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("この予約を削除しますか？")) return;
        await apiFetch(`/api/appointments/${btn.dataset.delAppt}`, { method: "DELETE" });
        showToast("予約を削除しました。");
        await loadAppointmentsWeek();
      });
    });
    board.querySelectorAll("[data-start-visit]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const appt = state.appointments.find((a) => a.id === Number(btn.dataset.startVisit));
        if (!appt || !appt.patient_id) return;
        await apiFetch(`/api/appointments/${appt.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "visited" }),
        });
        const visit = await apiFetch(`/api/patients/${appt.patient_id}/visits`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            visit_date: appt.visit_date,
            raw_memo: appt.memo || "",
          }),
        });
        showToast("来院済にして施術記録を開始しました。");
        await openVisitEditor(visit.id);
      });
    });
  }

  async function openApptModal(appt = null, presetDate = "") {
    if (!state.patients.length) await loadPatients();
    const sel = $("#af-patient-select");
    sel.innerHTML =
      `<option value="">-- 新規／手入力 --</option>` +
      state.patients
        .map((p) => `<option value="${p.id}">${escapeHtml(p.patient_code)} ${escapeHtml(p.name)}</option>`)
        .join("");

    const defaultDur = Number(state.settings?.gcal_default_duration_min || 60);
    state.editingApptId = appt ? appt.id : null;
    $("#appt-modal-title").textContent = appt ? "予約を編集" : `新規予約（基本 ${defaultDur}分）`;

    sel.value = appt?.patient_id ? String(appt.patient_id) : "";
    $("#af-patient-name").value = appt?.patient_name || "";
    $("#af-date").value = appt?.visit_date || presetDate || formatDateYMD(new Date());
    $("#af-duration").value = String(appt?.duration_minutes || defaultDur);
    $("#af-start").value = appt?.start_time || "10:00";
    $("#af-end").value = appt?.end_time || addMinutesToTime($("#af-start").value, $("#af-duration").value);
    $("#af-menu").value = appt?.menu || `整体コース（${defaultDur}分）`;
    $("#af-status").value = appt?.status || "scheduled";
    $("#af-memo").value = appt?.memo || "";
    $("#af-open-gcal").checked = !appt && (state.settings?.gcal_auto_open_on_create || "true") === "true";
    $("#af-gcal-open-wrap").classList.toggle("hidden", Boolean(appt));

    $("#appt-modal").classList.remove("hidden");
  }

  function closeApptModal() {
    $("#appt-modal").classList.add("hidden");
  }

  async function submitApptForm(e) {
    e.preventDefault();
    const pid = $("#af-patient-select").value;
    const payload = {
      patient_id: pid ? Number(pid) : null,
      patient_name: $("#af-patient-name").value.trim(),
      visit_date: $("#af-date").value,
      start_time: $("#af-start").value,
      end_time: $("#af-end").value,
      duration_minutes: Number($("#af-duration").value || 60),
      menu: $("#af-menu").value.trim(),
      status: $("#af-status").value,
      memo: $("#af-memo").value.trim(),
    };
    try {
      let saved;
      if (state.editingApptId) {
        saved = await apiFetch(`/api/appointments/${state.editingApptId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("予約を更新しました。");
      } else {
        saved = await apiFetch("/api/appointments", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("予約を登録しました。");
        if ($("#af-open-gcal").checked && saved.google_calendar_url) {
          window.open(saved.google_calendar_url, "_blank", "noopener");
        }
      }
      closeApptModal();
      await loadAppointmentsWeek();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // ============================
  // マスターメンテ（DB閲覧専用）
  // ============================
  async function loadMasterTables() {
    state.masterTables = await apiFetch("/api/master/tables");
    const list = $("#master-tables-list");
    list.innerHTML = state.masterTables
      .map(
        (t) => `
        <div class="master-table-card ${state.selectedMasterTable === t.table_name ? "active" : ""}" data-master-table="${escapeHtml(t.table_name)}">
          <div class="master-table-name">${escapeHtml(t.table_name)}</div>
          <div class="master-table-label">${escapeHtml(t.label)}</div>
          <div class="master-table-count">${t.row_count} 件 / ${t.columns.length} カラム</div>
        </div>
      `
      )
      .join("");

    list.querySelectorAll("[data-master-table]").forEach((card) => {
      card.addEventListener("click", () => viewMasterTable(card.dataset.masterTable));
    });

    if (!state.selectedMasterTable && state.masterTables.length) {
      await viewMasterTable(state.masterTables[0].table_name);
    } else if (state.selectedMasterTable) {
      await viewMasterTable(state.selectedMasterTable);
    }
  }

  async function viewMasterTable(tableName) {
    state.selectedMasterTable = tableName;
    $$(".master-table-card").forEach((c) => {
      c.classList.toggle("active", c.dataset.masterTable === tableName);
    });
    const data = await apiFetch(`/api/master/tables/${encodeURIComponent(tableName)}?limit=100`);
    $("#master-viewer-title").textContent = `${data.table_name} — ${data.label}`;
    $("#master-viewer-count").textContent = `最新 ${data.rows.length} 件を表示中（読み取り専用）`;

    const thead = $("#master-data-table thead");
    const tbody = $("#master-data-table tbody");
    thead.innerHTML = `<tr>${data.columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;
    if (!data.rows.length) {
      tbody.innerHTML = `<tr><td colspan="${data.columns.length}" style="text-align:center;color:var(--text-muted);padding:20px;">データはまだありません</td></tr>`;
    } else {
      tbody.innerHTML = data.rows
        .map(
          (row) =>
            `<tr>${data.columns
              .map((col) => {
                const v = row[col] === null || row[col] === undefined ? "" : String(row[col]);
                return `<td title="${escapeHtml(v)}">${escapeHtml(v)}</td>`;
              })
              .join("")}</tr>`
        )
        .join("");
    }
    $("#master-table-viewer").classList.remove("hidden");
  }

  // ============================
  // イベントバインド
  // ============================
  function bindEvents() {
    $("#nav-patients").addEventListener("click", async () => {
      switchView("view-patients");
      await loadPatients($("#patient-search-input").value);
    });
    $("#nav-visits-overview").addEventListener("click", async () => {
      switchView("view-visits-overview");
      await loadVisitsOverview();
    });
    $("#nav-appointments").addEventListener("click", async () => {
      switchView("view-appointments");
      await loadAppointmentsWeek();
    });
    $("#nav-master").addEventListener("click", async () => {
      switchView("view-master");
      await loadMasterTables();
    });
    $("#nav-settings").addEventListener("click", async () => {
      await loadSettings();
      switchView("view-settings");
    });

    // 設定タブ切替
    $$(".settings-tabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchSettingsTab(btn.dataset.settingsTab));
    });
    $("#btn-goto-settings-gcal").addEventListener("click", async () => {
      await loadSettings();
      switchView("view-settings");
      switchSettingsTab("gcal");
    });
    $("#btn-save-gcal-settings").addEventListener("click", saveGcalSettings);
    $("#btn-gen-embed-url").addEventListener("click", () => {
      const id = $("#master-gcal-id").value.trim();
      if (!id || id === "primary") {
        showToast("埋め込みURL自動生成には、GmailアドレスまたはカレンダーIDを入力してください。", true);
        return;
      }
      $("#master-gcal-embed-url").value = `https://calendar.google.com/calendar/embed?src=${encodeURIComponent(id)}&ctz=Asia%2FTokyo&mode=WEEK`;
      showToast("埋め込みURLを生成しました。「保存」を押して反映してください。");
    });

    // 施術一覧（日別・患者別）
    $("#btn-mode-by-date").addEventListener("click", () => {
      state.visitsOverviewMode = "date";
      $("#btn-mode-by-date").classList.add("active");
      $("#btn-mode-by-patient").classList.remove("active");
      renderVisitsOverview();
    });
    $("#btn-mode-by-patient").addEventListener("click", () => {
      state.visitsOverviewMode = "patient";
      $("#btn-mode-by-patient").classList.add("active");
      $("#btn-mode-by-date").classList.remove("active");
      renderVisitsOverview();
    });
    ["#vo-search", "#vo-date-from", "#vo-date-to", "#vo-status"].forEach((sel) => {
      $(sel).addEventListener("input", loadVisitsOverview);
      $(sel).addEventListener("change", loadVisitsOverview);
    });
    $("#btn-vo-reset").addEventListener("click", () => {
      $("#vo-search").value = "";
      $("#vo-date-from").value = "";
      $("#vo-date-to").value = "";
      $("#vo-status").value = "";
      loadVisitsOverview();
    });

    // 予約管理
    $("#btn-open-new-appt").addEventListener("click", () => openApptModal(null));
    $("#btn-close-appt-modal").addEventListener("click", closeApptModal);
    $("#btn-cancel-appt-modal").addEventListener("click", closeApptModal);
    $("#appt-form").addEventListener("submit", submitApptForm);
    $("#btn-open-gcal-direct").addEventListener("click", () => {
      window.open("https://calendar.google.com/", "_blank", "noopener");
    });
    $("#btn-week-prev").addEventListener("click", () => {
      state.weekStartDate.setDate(state.weekStartDate.getDate() - 7);
      loadAppointmentsWeek();
    });
    $("#btn-week-today").addEventListener("click", () => {
      state.weekStartDate = getMonday(new Date());
      loadAppointmentsWeek();
    });
    $("#btn-week-next").addEventListener("click", () => {
      state.weekStartDate.setDate(state.weekStartDate.getDate() + 7);
      loadAppointmentsWeek();
    });
    $("#af-patient-select").addEventListener("change", (e) => {
      const p = state.patients.find((x) => String(x.id) === e.target.value);
      if (p) $("#af-patient-name").value = p.name;
    });
    const syncEndTime = () => {
      $("#af-end").value = addMinutesToTime($("#af-start").value, $("#af-duration").value);
    };
    $("#af-start").addEventListener("change", syncEndTime);
    $("#af-duration").addEventListener("change", () => {
      syncEndTime();
      const m = $("#af-duration").value;
      if ($("#af-menu").value.startsWith("整体コース")) {
        $("#af-menu").value = `整体コース（${m}分）`;
      }
    });

    // マスターメンテ
    $("#btn-refresh-master-db").addEventListener("click", loadMasterTables);

    $("#patient-search-input").addEventListener("input", (e) => loadPatients(e.target.value));
    $("#btn-open-new-patient").addEventListener("click", () => openPatientModal(null));
    $("#btn-close-patient-modal").addEventListener("click", closePatientModal);
    $("#btn-cancel-patient-modal").addEventListener("click", closePatientModal);
    $("#patient-form").addEventListener("submit", submitPatientForm);

    $("#btn-seed-sample").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/seed-sample", { method: "POST" });
        await loadPatients();
        showToast(
          res.created_patients > 0
            ? `サンプル患者を ${res.created_patients} 名追加しました。`
            : "サンプル患者は既に追加されています。"
        );
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#btn-back-to-patients").addEventListener("click", async () => {
      switchView("view-patients");
      await loadPatients($("#patient-search-input").value);
    });
    $("#btn-open-patient-summary").addEventListener("click", () => {
      if (state.currentPatient) openPatientSummary(state.currentPatient.id);
    });
    $("#btn-back-from-summary").addEventListener("click", () => {
      if (state.currentPatient) openPatientDetail(state.currentPatient.id);
    });
    $("#btn-summary-new-visit").addEventListener("click", createNewVisitAndOpen);
    $("#btn-toggle-add-complaint").addEventListener("click", () => {
      $("#cf-started").value = formatDateYMD(new Date());
      $("#add-complaint-form").classList.toggle("hidden");
    });
    $("#btn-cancel-add-complaint").addEventListener("click", () => {
      $("#add-complaint-form").classList.add("hidden");
    });
    $("#add-complaint-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.currentPatient) return;
      await apiFetch(`/api/patients/${state.currentPatient.id}/complaints`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: $("#cf-title").value.trim(),
          started_date: $("#cf-started").value || formatDateYMD(new Date()),
          note: $("#cf-note").value.trim(),
          is_initial: false,
          status: "active",
        }),
      });
      $("#cf-title").value = "";
      $("#cf-note").value = "";
      showToast("新しい主訴（継続中）を追加しました。");
      await openPatientSummary(state.currentPatient.id);
    });

    $("#btn-edit-patient").addEventListener("click", () => openPatientModal(state.currentPatient));
    $("#btn-delete-patient").addEventListener("click", async () => {
      if (!state.currentPatient) return;
      if (!confirm(`${state.currentPatient.name} 様のカルテとすべての施術履歴を削除しますか？`)) return;
      await apiFetch(`/api/patients/${state.currentPatient.id}`, { method: "DELETE" });
      showToast("患者データを削除しました。");
      switchView("view-patients");
      await loadPatients();
    });

    $("#btn-new-visit").addEventListener("click", createNewVisitAndOpen);
    $("#btn-back-to-patient").addEventListener("click", () => openPatientDetail(state.currentPatient.id));
    $("#btn-delete-visit").addEventListener("click", async () => {
      if (!state.currentVisit) return;
      if (!confirm("この施術記録を削除しますか？")) return;
      await apiFetch(`/api/visits/${state.currentVisit.id}`, { method: "DELETE" });
      showToast("施術記録を削除しました。");
      await openPatientDetail(state.currentPatient.id);
    });

    // ステッパー
    $$(".step-pill").forEach((pill) => {
      pill.addEventListener("click", () => setStep(Number(pill.dataset.step)));
    });
    $("#btn-goto-step1").addEventListener("click", () => setStep(1));
    $("#btn-goto-step2").addEventListener("click", () => setStep(2));

    // 録音＆音声ファイル
    $("#btn-record-toggle").addEventListener("click", toggleRecording);
    $("#audio-file-input").addEventListener("change", async (e) => {
      const files = Array.from(e.target.files || []);
      if (!files.length) return;
      try {
        showLoading("音声ファイルをアップロード中...");
        for (const f of files) await uploadMediaFile(f, "audio", "voice");
        showToast("音声ファイルを登録しました。");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        hideLoading();
        e.target.value = "";
      }
    });

    // 写真アップロード＆ドラッグ＆カメラ
    $("#photo-file-input").addEventListener("change", async (e) => {
      const files = Array.from(e.target.files || []);
      if (!files.length) return;
      const tag = $("#photo-tag-select").value;
      try {
        showLoading("写真をアップロード中...");
        for (const f of files) await uploadMediaFile(f, "photo", tag);
        showToast("写真を登録しました。");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        hideLoading();
        e.target.value = "";
      }
    });

    const dz = $("#photo-dropzone");
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", async (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      const files = Array.from(e.dataTransfer.files || []).filter((f) => f.type.startsWith("image/"));
      if (!files.length) return;
      const tag = $("#photo-tag-select").value;
      try {
        showLoading("写真をアップロード中...");
        for (const f of files) await uploadMediaFile(f, "photo", tag);
        showToast(`${files.length}枚の写真を登録しました。`);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        hideLoading();
      }
    });

    $("#btn-open-camera").addEventListener("click", openCameraModal);
    $("#btn-close-camera-modal").addEventListener("click", closeCameraModal);
    $("#btn-cancel-camera").addEventListener("click", closeCameraModal);
    $("#btn-capture-photo").addEventListener("click", captureCameraPhoto);

    // Step 1 / 2 保存＆AI実行
    $("#btn-save-step1").addEventListener("click", async () => {
      if (!state.currentVisit) return;
      state.currentVisit = await apiFetch(`/api/visits/${state.currentVisit.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          visit_date: $("#visit-date-input").value,
          raw_memo: $("#visit-raw-memo").value,
        }),
      });
      showToast("メモを保存しました。");
    });

    $("#btn-run-ai-analyze").addEventListener("click", runAIAnalyze);

    $("#btn-save-step2").addEventListener("click", async () => {
      if (!state.currentVisit) return;
      const payload = { ...collectStep2Payload(), status: "edited" };
      state.currentVisit = await apiFetch(`/api/visits/${state.currentVisit.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showToast("手直ししたカルテ内容を保存しました。");
    });

    $("#btn-run-ai-advice").addEventListener("click", runAIAdvice);

    // Step 3 アドバイス表操作
    $("#toggle-print-photos").addEventListener("change", renderAdviceSheet);
    $("#btn-save-advice-edits").addEventListener("click", saveAdviceEdits);
    $("#btn-copy-advice").addEventListener("click", copyAdviceText);
    $("#btn-print-advice").addEventListener("click", async () => {
      await saveAdviceEdits();
      window.print();
    });

    // 設定・バックアップ
    $("#btn-save-settings").addEventListener("click", saveSettings);
    $("#btn-clear-gemini-key").addEventListener("click", async () => {
      if (!confirm("登録済みの Gemini API キーを削除しますか？")) return;
      await apiFetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ gemini_api_key: "" }),
      });
      await loadSettings();
      showToast("Gemini API キーを削除しました。");
    });
    $("#btn-clear-openai-key").addEventListener("click", async () => {
      if (!confirm("登録済みの OpenAI (ChatGPT) API キーを削除しますか？")) return;
      await apiFetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ openai_api_key: "" }),
      });
      await loadSettings();
      showToast("OpenAI API キーを削除しました。");
    });

    $("#btn-export-backup").addEventListener("click", () => {
      window.location.href = "/api/backup/export";
      showToast("バックアップ ZIP のダウンロードを開始しました。");
    });

    $("#btn-restore-backup").addEventListener("click", async () => {
      const file = $("#backup-file-input").files?.[0];
      if (!file) {
        showToast("復元するバックアップ ZIP ファイルを選択してください。", true);
        return;
      }
      if (!confirm("現在のデータをバックアップの内容で上書き復元します。\n（復元前に現在のデータは自動退避されます）よろしいですか？")) {
        return;
      }
      const fd = new FormData();
      fd.append("file", file);
      try {
        showLoading("バックアップを復元しています...");
        await apiFetch("/api/backup/restore", { method: "POST", body: fd });
        await loadSettings();
        await loadPatients();
        showToast("バックアップから復元しました！");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        hideLoading();
        $("#backup-file-input").value = "";
      }
    });
  }

  // 初期化
  async function init() {
    bindEvents();
    try {
      await loadSettings();
      await loadPatients();
    } catch (err) {
      showToast("初期データの読み込みに失敗しました: " + err.message, true);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();

