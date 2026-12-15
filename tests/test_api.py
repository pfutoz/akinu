from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SEITAI_DATA_DIR", str(tmp_path / "data"))
    from app.database import init_db
    from app.main import app

    init_db()
    with TestClient(app) as tc:
        yield tc


def test_patient_crud_and_no_blood_pressure(client: TestClient):
    # 登録
    res = client.post(
        "/api/patients",
        json={
            "name": "テスト 太郎",
            "kana": "テスト タロウ",
            "birth_date": "1985-04-01",
            "gender": "男性",
            "phone": "090-0000-1111",
            "chief_complaint": "右肩の張りと腰痛",
            "precautions": "強い刺激はNG",
        },
    )
    assert res.status_code == 201
    patient = res.json()
    assert patient["patient_code"].startswith("P-")
    assert "blood_pressure" not in patient

    # 検索
    res_list = client.get("/api/patients", params={"q": "タロウ"})
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    # 更新
    res_upd = client.put(
        f"/api/patients/{patient['id']}",
        json={"chief_complaint": "腰痛がやや軽減"},
    )
    assert res_upd.status_code == 200
    assert res_upd.json()["chief_complaint"] == "腰痛がやや軽減"


def test_core_ai_workflow_and_media(client: TestClient):
    # 患者作成
    p = client.post("/api/patients", json={"name": "整体 花子", "chief_complaint": "首こり"}).json()

    # 施術記録作成
    v = client.post(f"/api/patients/{p['id']}/visits", json={"raw_memo": "右首に強い張り"}).json()
    assert "blood_pressure" not in v
    visit_id = v["id"]

    # 音声・写真アップロード
    res_audio = client.post(
        f"/api/visits/{visit_id}/media",
        files={"file": ("memo.webm", b"dummy-audio-bytes", "audio/webm")},
        data={"media_type": "audio", "tag": "voice"},
    )
    assert res_audio.status_code == 201
    assert "/" in res_audio.json()["file_path"]
    assert "\\" not in res_audio.json()["file_path"]

    # 最小の有効PNGヘッダ付きダミー画像
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01"
        b"\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    res_photo = client.post(
        f"/api/visits/{visit_id}/media",
        files={"file": ("posture.png", tiny_png, "image/png")},
        data={"media_type": "photo", "tag": "posture_side"},
    )
    assert res_photo.status_code == 201

    # Step 1 -> Step 2: AI現状整理（デモモード）
    res_ai1 = client.post(f"/api/visits/{visit_id}/ai-analyze", json={"raw_memo": "右首に強い張り・巻き肩あり"})
    assert res_ai1.status_code == 200
    body1 = res_ai1.json()
    assert body1["is_demo"] is True
    assert body1["visit"]["status"] == "analyzed"
    assert "巻き肩" in body1["visit"]["symptoms"]
    assert "姿勢写真（側面）" in body1["visit"]["posture_findings"]

    # Step 2: 整体師が手直し保存
    edited_symptoms = "右首から肩甲骨にかけての張り（整体師手直し済）"
    res_edit = client.put(
        f"/api/visits/{visit_id}",
        json={"symptoms": edited_symptoms, "status": "edited"},
    )
    assert res_edit.status_code == 200
    assert res_edit.json()["symptoms"] == edited_symptoms

    # Step 2 -> Step 3: 手直し後の文言を再度AIへ渡してアドバイス表生成
    res_ai2 = client.post(
        f"/api/visits/{visit_id}/ai-advice",
        json={"symptoms": edited_symptoms, "treatment": "頸部・肩甲骨の筋膜調整"},
    )
    assert res_ai2.status_code == 200
    body2 = res_ai2.json()
    assert body2["visit"]["status"] == "completed"
    advice = body2["visit"]["advice"]
    assert advice is not None
    assert "整体師手直し済" in advice["current_state_summary"]
    assert len(advice["self_care_items"]) >= 2


def test_settings_gemini_and_openai_switch(client: TestClient):
    res = client.put(
        "/api/settings",
        json={
            "ai_provider": "openai",
            "gemini_api_key": "AIza-test-gemini-key-1234",
            "openai_api_key": "sk-test-openai-key-9876",
            "clinic_name": "テスト整体院",
        },
    )
    assert res.status_code == 200
    s = res.json()
    assert s["ai_provider"] == "openai"
    assert s["has_gemini_key"] is True
    assert s["has_openai_key"] is True
    assert s["has_api_key"] is True
    assert s["clinic_name"] == "テスト整体院"


def test_backup_export_and_restore(client: TestClient):
    p = client.post("/api/patients", json={"name": "バックアップ 確認"}).json()

    # エクスポート
    res_exp = client.get("/api/backup/export")
    assert res_exp.status_code == 200
    zip_bytes = res_exp.content
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        assert "seitai.db" in zf.namelist()

    # 患者を削除してから復元
    client.delete(f"/api/patients/{p['id']}")
    assert len(client.get("/api/patients").json()) == 0

    res_rst = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", zip_bytes, "application/zip")},
    )
    assert res_rst.status_code == 200
    patients_after = client.get("/api/patients").json()
    assert len(patients_after) == 1
    assert patients_after[0]["name"] == "バックアップ 確認"


def test_visits_overview_appointments_and_master_db(client: TestClient):
    # 患者と施術記録を作成
    p = client.post("/api/patients", json={"name": "予約 テスト", "chief_complaint": "腰痛"}).json()
    v = client.post(f"/api/patients/{p['id']}/visits", json={"visit_date": "2026-12-15", "raw_memo": "腰張り"}).json()

    # 日別・患者別施術一覧 API
    res_vo = client.get("/api/visits", params={"date_from": "2026-12-01", "date_to": "2026-12-31"})
    assert res_vo.status_code == 200
    items = res_vo.json()
    assert len(items) == 1
    assert items[0]["id"] == v["id"]
    assert items[0]["patient_name"] == "予約 テスト"

    # 予約管理（基本60分で end_time 自動計算 & GoogleカレンダーURL生成）
    res_appt = client.post(
        "/api/appointments",
        json={
            "patient_id": p["id"],
            "patient_name": p["name"],
            "visit_date": "2026-12-20",
            "start_time": "14:00",
            "duration_minutes": 60,
            "menu": "整体コース（60分）",
        },
    )
    assert res_appt.status_code == 201
    appt = res_appt.json()
    assert appt["end_time"] == "15:00"
    assert "calendar.google.com/calendar/render" in appt["google_calendar_url"]
    assert "20261220T140000%2F20261220T150000" in appt["google_calendar_url"]

    # ICS ダウンロード確認
    res_ics = client.get(f"/api/appointments/{appt['id']}/ics")
    assert res_ics.status_code == 200
    assert "BEGIN:VEVENT" in res_ics.text

    # マスターメンテ（DB閲覧専用 & APIキーマスク確認）
    client.put("/api/settings", json={"gemini_api_key": "AIza-secret-12345678"})
    res_tables = client.get("/api/master/tables")
    assert res_tables.status_code == 200
    table_names = {t["table_name"] for t in res_tables.json()}
    assert {"patients", "visits", "appointments", "app_settings"}.issubset(table_names)

    res_settings_tbl = client.get("/api/master/tables/app_settings")
    assert res_settings_tbl.status_code == 200
    rows_by_key = {r["key"]: r["value"] for r in res_settings_tbl.json()["rows"]}
    assert "secret" not in rows_by_key["gemini_api_key"]


def test_patient_summary_and_complaint_lifecycle(client: TestClient):
    # 初診時の主訴付きで患者登録 -> 自動で初診時主訴が継続中として登録される
    p = client.post(
        "/api/patients",
        json={"name": "経過 確認", "first_visit_date": "2026-12-01", "chief_complaint": "腰痛"},
    ).json()

    s1 = client.get(f"/api/patients/{p['id']}/summary").json()
    assert s1["stats"]["active_complaints"] == 1
    assert s1["stats"]["resolved_complaints"] == 0
    assert s1["complaints"][0]["title"] == "腰痛"
    assert s1["complaints"][0]["is_initial"] == 1
    assert s1["complaints"][0]["status"] == "active"

    # 通院中に新たな主訴「右肩のハリ」を追加
    c2 = client.post(
        f"/api/patients/{p['id']}/complaints",
        json={"title": "右肩のハリ", "started_date": "2026-12-10", "note": "PC作業増加"},
    ).json()
    assert c2["status"] == "active"

    # 初診時の「腰痛」を 2026-12-15 解消として記録
    initial_cid = s1["complaints"][0]["id"]
    upd = client.put(
        f"/api/complaints/{initial_cid}",
        json={"status": "resolved", "resolved_date": "2026-12-15"},
    ).json()
    assert upd["status"] == "resolved"
    assert upd["resolved_date"] == "2026-12-15"

    # サマリー再確認：継続中1件（右肩のハリ）、解消済1件（腰痛）、初診時主訴は固定保持
    s2 = client.get(f"/api/patients/{p['id']}/summary").json()
    assert s2["patient"]["chief_complaint"] == "腰痛"
    assert s2["stats"]["active_complaints"] == 1
    assert s2["stats"]["resolved_complaints"] == 1



