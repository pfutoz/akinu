(() => {
  const state = {
    settings: null,
    patients: [],
    currentPatient: null,
    currentVisits: [],
    currentVisit: null,
    editingPatientId: null,
    currentStep: 1,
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
    if (viewId === "view-settings") {
      $("#nav-settings").classList.add("active");
    } else {
      $("#nav-patients").classList.add("active");
    }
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

    $("#sidebar-clinic-name").textContent = s.clinic_name || "整体院カルテ";
    const providerName = s.ai_provider === "openai" ? "ChatGPT" : "Gemini";
    const statusText = s.has_api_key
      ? `✅ ${providerName} 接続済`
      : `🧪 デモモード (${providerName}未設定)`;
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
                <span class="visit-date-title">📅 ${escapeHtml(v.visit_date)}</span>
                <span class="badge badge-status-${escapeHtml(v.status)}" style="margin-left:8px;">${escapeHtml(statusLabel)}</span>
              </div>
              <div style="font-size:12px;color:var(--text-muted)">
                🎙️ 音声 ${v.audio_count || 0}件 / 📷 写真 ${v.photo_count || 0}枚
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
  // イベントバインド
  // ============================
  function bindEvents() {
    $("#nav-patients").addEventListener("click", async () => {
      switchView("view-patients");
      await loadPatients($("#patient-search-input").value);
    });
    $("#nav-settings").addEventListener("click", async () => {
      await loadSettings();
      switchView("view-settings");
    });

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

