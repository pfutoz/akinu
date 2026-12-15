from __future__ import annotations

import json
import mimetypes
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .ai_service import analyze_visit_media, generate_advice_sheet
from .backup_service import create_backup_zip_bytes, restore_backup_zip_bytes
from .database import (
    BASE_DIR,
    generate_next_patient_code,
    get_connection,
    get_data_dir,
    get_media_dir,
    get_settings_dict,
    init_db,
    now_iso,
    seed_sample_data,
)
from .schemas import AdviceSheetData, PatientCreate, PatientUpdate, SettingsUpdate, VisitCreate, VisitUpdate

STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="整体院カルテ＆AIアドバイス作成アプリ", lifespan=lifespan)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _row_to_visit_dict(row: Any, media_rows: list[Any] | None = None) -> dict[str, Any]:
    d = dict(row)
    advice_raw = d.get("advice_json") or ""
    if advice_raw:
        try:
            d["advice"] = json.loads(advice_raw)
        except json.JSONDecodeError:
            d["advice"] = None
    else:
        d["advice"] = None

    if media_rows is not None:
        d["media"] = [
            {
                **dict(m),
                "url": f"/api/media/{m['id']}/file",
            }
            for m in media_rows
        ]
    return d


def _safe_unlink_media(rel_path: str) -> None:
    if not rel_path:
        return
    try:
        full = (get_data_dir() / Path(rel_path)).resolve()
        if str(full).startswith(str(get_data_dir().resolve())) and full.exists():
            full.unlink()
    except OSError:
        pass


@app.get("/")
def serve_index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return {"message": "Frontend not found."}
    return FileResponse(index_path)


# =========================
# 患者 API
# =========================
@app.get("/api/patients")
def list_patients(q: str = Query(default="", description="検索キーワード")):
    kw = f"%{q.strip()}%"
    with get_connection() as conn:
        if q.strip():
            rows = conn.execute(
                """
                SELECT
                    p.*,
                    COUNT(v.id) AS visit_count,
                    MAX(v.visit_date) AS last_visit_date
                FROM patients p
                LEFT JOIN visits v ON v.patient_id = p.id
                WHERE p.patient_code LIKE ?
                   OR p.name LIKE ?
                   OR p.kana LIKE ?
                   OR p.chief_complaint LIKE ?
                   OR p.phone LIKE ?
                GROUP BY p.id
                ORDER BY p.updated_at DESC, p.id DESC
                """,
                (kw, kw, kw, kw, kw),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT
                    p.*,
                    COUNT(v.id) AS visit_count,
                    MAX(v.visit_date) AS last_visit_date
                FROM patients p
                LEFT JOIN visits v ON v.patient_id = p.id
                GROUP BY p.id
                ORDER BY p.updated_at DESC, p.id DESC
                """
            ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/patients", status_code=201)
def create_patient(payload: PatientCreate):
    now = now_iso()
    first_visit = payload.first_visit_date.strip() or date.today().isoformat()
    with get_connection() as conn:
        code = (payload.patient_code or "").strip() or generate_next_patient_code(conn)
        dup = conn.execute("SELECT 1 FROM patients WHERE patient_code = ?", (code,)).fetchone()
        if dup:
            raise HTTPException(status_code=400, detail=f"患者番号 {code} は既に登録されています。")

        cur = conn.execute(
            """
            INSERT INTO patients (
                patient_code, name, kana, birth_date, gender, phone,
                first_visit_date, chief_complaint, medical_history, precautions,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                payload.name.strip(),
                payload.kana.strip(),
                payload.birth_date.strip(),
                payload.gender.strip(),
                payload.phone.strip(),
                first_visit,
                payload.chief_complaint.strip(),
                payload.medical_history.strip(),
                payload.precautions.strip(),
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM patients WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@app.get("/api/patients/{patient_id}")
def get_patient_detail(patient_id: int):
    with get_connection() as conn:
        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not patient:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")

        visit_rows = conn.execute(
            """
            SELECT
                v.*,
                (SELECT COUNT(*) FROM visit_media m WHERE m.visit_id = v.id AND m.media_type = 'audio') AS audio_count,
                (SELECT COUNT(*) FROM visit_media m WHERE m.visit_id = v.id AND m.media_type = 'photo') AS photo_count
            FROM visits v
            WHERE v.patient_id = ?
            ORDER BY v.visit_date DESC, v.id DESC
            """,
            (patient_id,),
        ).fetchall()

    return {
        "patient": dict(patient),
        "visits": [_row_to_visit_dict(v) for v in visit_rows],
    }


@app.put("/api/patients/{patient_id}")
def update_patient(patient_id: int, payload: PatientUpdate):
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")

        data = payload.model_dump(exclude_unset=True)
        if not data:
            return dict(existing)

        if "patient_code" in data and data["patient_code"] is not None:
            new_code = data["patient_code"].strip()
            dup = conn.execute(
                "SELECT 1 FROM patients WHERE patient_code = ? AND id != ?",
                (new_code, patient_id),
            ).fetchone()
            if dup:
                raise HTTPException(status_code=400, detail=f"患者番号 {new_code} は既に使用されています。")
            data["patient_code"] = new_code

        fields = []
        values: list[Any] = []
        for k, v in data.items():
            if v is not None:
                fields.append(f"{k} = ?")
                values.append(v.strip() if isinstance(v, str) else v)

        fields.append("updated_at = ?")
        values.append(now_iso())
        values.append(patient_id)

        conn.execute(f"UPDATE patients SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        updated = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
    return dict(updated)


@app.delete("/api/patients/{patient_id}")
def delete_patient(patient_id: int):
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")

        media_rows = conn.execute(
            """
            SELECT m.file_path
            FROM visit_media m
            INNER JOIN visits v ON v.id = m.visit_id
            WHERE v.patient_id = ?
            """,
            (patient_id,),
        ).fetchall()
        conn.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
        conn.commit()

    for m in media_rows:
        _safe_unlink_media(m["file_path"])
    return {"deleted": True}


# =========================
# 施術記録 API
# =========================
@app.post("/api/patients/{patient_id}/visits", status_code=201)
def create_visit(patient_id: int, payload: VisitCreate):
    now = now_iso()
    visit_date = (payload.visit_date or "").strip() or date.today().isoformat()
    with get_connection() as conn:
        patient = conn.execute("SELECT id FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not patient:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")

        cur = conn.execute(
            """
            INSERT INTO visits (
                patient_id, visit_date, status, raw_memo, created_at, updated_at
            ) VALUES (?, ?, 'draft', ?, ?, ?)
            """,
            (patient_id, visit_date, payload.raw_memo.strip(), now, now),
        )
        conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (now, patient_id))
        conn.commit()
        visit = conn.execute("SELECT * FROM visits WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_visit_dict(visit, [])


@app.get("/api/visits/{visit_id}")
def get_visit_detail(visit_id: int):
    with get_connection() as conn:
        visit = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")
        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (visit["patient_id"],)).fetchone()
        media_rows = conn.execute(
            "SELECT * FROM visit_media WHERE visit_id = ? ORDER BY id ASC", (visit_id,)
        ).fetchall()
    result = _row_to_visit_dict(visit, media_rows)
    result["patient"] = dict(patient) if patient else None
    return result


@app.put("/api/visits/{visit_id}")
def update_visit(visit_id: int, payload: VisitUpdate):
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")

        data = payload.model_dump(exclude_unset=True)
        fields: list[str] = []
        values: list[Any] = []

        if "advice" in data:
            advice_val = data.pop("advice")
            if advice_val is not None:
                fields.append("advice_json = ?")
                values.append(json.dumps(advice_val, ensure_ascii=False))

        for k, v in data.items():
            if v is not None:
                fields.append(f"{k} = ?")
                values.append(v)

        if fields:
            fields.append("updated_at = ?")
            values.append(now_iso())
            values.append(visit_id)
            conn.execute(f"UPDATE visits SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()

        updated = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        media_rows = conn.execute(
            "SELECT * FROM visit_media WHERE visit_id = ? ORDER BY id ASC", (visit_id,)
        ).fetchall()
    return _row_to_visit_dict(updated, media_rows)


@app.delete("/api/visits/{visit_id}")
def delete_visit(visit_id: int):
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")
        media_rows = conn.execute(
            "SELECT file_path FROM visit_media WHERE visit_id = ?", (visit_id,)
        ).fetchall()
        conn.execute("DELETE FROM visits WHERE id = ?", (visit_id,))
        conn.commit()

    for m in media_rows:
        _safe_unlink_media(m["file_path"])
    return {"deleted": True}


# =========================
# 音声・写真メディア API
# =========================
@app.post("/api/visits/{visit_id}/media", status_code=201)
async def upload_media(
    visit_id: int,
    file: UploadFile = File(...),
    media_type: str = Form(...),
    tag: str = Form(default="other"),
):
    if media_type not in ("audio", "photo"):
        raise HTTPException(status_code=400, detail="media_type は audio または photo を指定してください。")

    with get_connection() as conn:
        visit = conn.execute("SELECT id FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="空のファイルはアップロードできません。")

    original_name = file.filename or f"{media_type}.bin"
    ext = Path(original_name).suffix.lower()
    mime = (file.content_type or "").split(";")[0].strip()
    if not ext:
        guessed_ext = mimetypes.guess_extension(mime) or (".webm" if media_type == "audio" else ".jpg")
        ext = guessed_ext

    visit_folder = get_media_dir() / f"visit_{visit_id}"
    visit_folder.mkdir(parents=True, exist_ok=True)
    saved_name = f"{uuid.uuid4().hex}{ext}"
    saved_path = visit_folder / saved_name
    saved_path.write_bytes(content)

    # Windows / Mac 互換のため POSIX 形式の相対パスで保存
    rel_posix = saved_path.relative_to(get_data_dir()).as_posix()
    now = now_iso()

    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO visit_media (
                visit_id, media_type, tag, file_path, mime_type, original_name, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (visit_id, media_type, tag, rel_posix, mime, original_name, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM visit_media WHERE id = ?", (cur.lastrowid,)).fetchone()

    return {**dict(row), "url": f"/api/media/{row['id']}/file"}


@app.get("/api/media/{media_id}/file")
def get_media_file(media_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM visit_media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="メディアが見つかりません。")

    full_path = (get_data_dir() / Path(row["file_path"])).resolve()
    if not str(full_path).startswith(str(get_data_dir().resolve())) or not full_path.exists():
        raise HTTPException(status_code=404, detail="ファイルが存在しません。")

    media_type = row["mime_type"] or mimetypes.guess_type(str(full_path))[0] or "application/octet-stream"
    return FileResponse(full_path, media_type=media_type)


@app.delete("/api/media/{media_id}")
def delete_media(media_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM visit_media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="メディアが見つかりません。")
        conn.execute("DELETE FROM visit_media WHERE id = ?", (media_id,))
        conn.commit()

    _safe_unlink_media(row["file_path"])
    return {"deleted": True}


# =========================
# AI ワークフロー API (Gemini)
# =========================
@app.post("/api/visits/{visit_id}/ai-analyze")
def run_ai_analyze(visit_id: int, payload: Optional[VisitUpdate] = None):
    """Step 1 -> Step 2: 音声・写真・メモを Gemini へ送り、文字化＆現状整理を画面へ返す。"""
    with get_connection() as conn:
        visit = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")

        raw_memo = visit["raw_memo"] or ""
        if payload and payload.raw_memo is not None:
            raw_memo = payload.raw_memo
            conn.execute(
                "UPDATE visits SET raw_memo = ?, updated_at = ? WHERE id = ?",
                (raw_memo, now_iso(), visit_id),
            )
            conn.commit()

        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (visit["patient_id"],)).fetchone()
        media_rows = conn.execute(
            "SELECT * FROM visit_media WHERE visit_id = ? ORDER BY id ASC", (visit_id,)
        ).fetchall()
        settings = get_settings_dict(conn)

    if not media_rows and not raw_memo.strip():
        raise HTTPException(
            status_code=400,
            detail="音声・写真・補足メモのいずれかを入力してからAI整理を実行してください。",
        )

    try:
        analysis, is_demo, message = analyze_visit_media(
            provider=settings.get("ai_provider", "gemini"),
            gemini_api_key=settings.get("gemini_api_key", ""),
            gemini_model=settings.get("gemini_model", "gemini-2.5-flash"),
            openai_api_key=settings.get("openai_api_key", ""),
            openai_model=settings.get("openai_model", "gpt-4o-mini"),
            patient_context=dict(patient) if patient else {},
            raw_memo=raw_memo,
            media_items=[dict(m) for m in media_rows],
            data_dir=get_data_dir(),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"AI解析中にエラーが発生しました: {exc}",
        ) from exc

    now = now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE visits
            SET status = 'analyzed',
                transcript = ?,
                symptoms = ?,
                posture_findings = ?,
                before_condition = ?,
                treatment = ?,
                after_condition = ?,
                therapist_notes = ?,
                ai_raw_analysis_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                analysis.transcript,
                analysis.symptoms,
                analysis.posture_findings,
                analysis.before_condition,
                analysis.treatment,
                analysis.after_condition,
                analysis.therapist_notes,
                analysis.model_dump_json(),
                now,
                visit_id,
            ),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        media_rows = conn.execute(
            "SELECT * FROM visit_media WHERE visit_id = ? ORDER BY id ASC", (visit_id,)
        ).fetchall()

    return {
        "visit": _row_to_visit_dict(updated, media_rows),
        "is_demo": is_demo,
        "message": message,
    }


@app.post("/api/visits/{visit_id}/ai-advice")
def run_ai_advice(visit_id: int, payload: Optional[VisitUpdate] = None):
    """Step 2 -> Step 3: 整体師が手直しした文言をもう一度 Gemini へ渡し、最終アドバイス表を生成する。"""
    with get_connection() as conn:
        visit = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="施術記録が見つかりません。")

        # 手直し後の最新文言が送られてきていれば先に保存する
        if payload:
            editable_fields = (
                "transcript",
                "symptoms",
                "posture_findings",
                "before_condition",
                "treatment",
                "after_condition",
                "therapist_notes",
                "raw_memo",
            )
            data = payload.model_dump(exclude_unset=True)
            sets = []
            vals: list[Any] = []
            for f in editable_fields:
                if f in data and data[f] is not None:
                    sets.append(f"{f} = ?")
                    vals.append(data[f])
            if sets:
                sets.append("status = 'edited'")
                sets.append("updated_at = ?")
                vals.append(now_iso())
                vals.append(visit_id)
                conn.execute(f"UPDATE visits SET {', '.join(sets)} WHERE id = ?", vals)
                conn.commit()
                visit = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()

        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (visit["patient_id"],)).fetchone()
        settings = get_settings_dict(conn)

    visit_dict = dict(visit)
    if not any(
        (visit_dict.get(k) or "").strip()
        for k in ("symptoms", "posture_findings", "before_condition", "treatment", "after_condition", "therapist_notes")
    ):
        raise HTTPException(
            status_code=400,
            detail="アドバイス表を作成するためのカルテ内容が空です。先に現状整理または手入力を行ってください。",
        )

    try:
        advice, is_demo, message = generate_advice_sheet(
            provider=settings.get("ai_provider", "gemini"),
            gemini_api_key=settings.get("gemini_api_key", ""),
            gemini_model=settings.get("gemini_model", "gemini-2.5-flash"),
            openai_api_key=settings.get("openai_api_key", ""),
            openai_model=settings.get("openai_model", "gpt-4o-mini"),
            patient_context=dict(patient) if patient else {},
            visit_data=visit_dict,
            clinic_name=settings.get("clinic_name", ""),
            therapist_name=settings.get("therapist_name", ""),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"AIアドバイス表の作成中にエラーが発生しました: {exc}",
        ) from exc

    now = now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE visits
            SET status = 'completed',
                advice_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (advice.model_dump_json(), now, visit_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
        media_rows = conn.execute(
            "SELECT * FROM visit_media WHERE visit_id = ? ORDER BY id ASC", (visit_id,)
        ).fetchall()

    return {
        "visit": _row_to_visit_dict(updated, media_rows),
        "is_demo": is_demo,
        "message": message,
    }


# =========================
# 設定・サンプル・バックアップ API
# =========================
def _mask_key(key: str) -> str:
    if not key:
        return ""
    return f"{key[:4]}...{key[-4:]}" if len(key) > 8 else "****"


@app.get("/api/settings")
def get_settings():
    with get_connection() as conn:
        s = get_settings_dict(conn)
    gemini_key = s.get("gemini_api_key", "")
    openai_key = s.get("openai_api_key", "")
    provider = s.get("ai_provider", "gemini")
    active_has_key = bool(openai_key.strip()) if provider == "openai" else bool(gemini_key.strip())
    return {
        "clinic_name": s.get("clinic_name", ""),
        "therapist_name": s.get("therapist_name", ""),
        "clinic_contact": s.get("clinic_contact", ""),
        "ai_provider": provider,
        "gemini_model": s.get("gemini_model", "gemini-2.5-flash"),
        "has_gemini_key": bool(gemini_key.strip()),
        "gemini_key_masked": _mask_key(gemini_key),
        "openai_model": s.get("openai_model", "gpt-4o-mini"),
        "has_openai_key": bool(openai_key.strip()),
        "openai_key_masked": _mask_key(openai_key),
        "has_api_key": active_has_key,
    }


@app.put("/api/settings")
def update_settings(payload: SettingsUpdate):
    data = payload.model_dump(exclude_unset=True)
    with get_connection() as conn:
        for k, v in data.items():
            if v is None:
                continue
            conn.execute(
                """
                INSERT INTO app_settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (k, v.strip()),
            )
        conn.commit()
    return get_settings()


@app.post("/api/seed-sample")
def api_seed_sample():
    return seed_sample_data()


@app.get("/api/backup/export")
def export_backup():
    zip_bytes, filename = create_backup_zip_bytes()
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/backup/restore")
async def restore_backup(file: UploadFile = File(...)):
    content = await file.read()
    try:
        return restore_backup_zip_bytes(content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
