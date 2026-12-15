from __future__ import annotations

import json
import mimetypes
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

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
from .schemas import (
    AdviceSheetData,
    AppointmentCreate,
    AppointmentUpdate,
    ComplaintCreate,
    ComplaintUpdate,
    PatientCreate,
    PatientUpdate,
    SettingsUpdate,
    VisitCreate,
    VisitUpdate,
)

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
        new_patient_id = cur.lastrowid
        # 初診時の主訴が入力されていれば、主訴トラッカーにも自動で初診時主訴(継続中)として登録
        if payload.chief_complaint.strip():
            conn.execute(
                """
                INSERT INTO patient_complaints (
                    patient_id, title, is_initial, started_date, status, resolved_date, note, created_at, updated_at
                ) VALUES (?, ?, 1, ?, 'active', '', '初診時の主訴', ?, ?)
                """,
                (new_patient_id, payload.chief_complaint.strip(), first_visit, now, now),
            )
            conn.commit()
        row = conn.execute("SELECT * FROM patients WHERE id = ?", (new_patient_id,)).fetchone()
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
# 患者サマリー & 主訴の経過管理 API
# =========================
def _ensure_initial_complaint(conn: Any, patient_row: Any) -> None:
    """既存患者で主訴履歴が未作成かつ初診時主訴がある場合、初診時主訴を自動シードする。"""
    cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM patient_complaints WHERE patient_id = ?",
        (patient_row["id"],),
    ).fetchone()["c"]
    if cnt == 0 and (patient_row["chief_complaint"] or "").strip():
        now = now_iso()
        started = (patient_row["first_visit_date"] or "").strip() or date.today().isoformat()
        conn.execute(
            """
            INSERT INTO patient_complaints (
                patient_id, title, is_initial, started_date, status, resolved_date, note, created_at, updated_at
            ) VALUES (?, ?, 1, ?, 'active', '', '初診時の主訴', ?, ?)
            """,
            (patient_row["id"], patient_row["chief_complaint"].strip(), started, now, now),
        )
        conn.commit()


@app.get("/api/patients/{patient_id}/summary")
def get_patient_summary(patient_id: int):
    with get_connection() as conn:
        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not patient:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")

        _ensure_initial_complaint(conn, patient)

        complaints = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM patient_complaints
                WHERE patient_id = ?
                ORDER BY
                    CASE WHEN status = 'active' THEN 0 ELSE 1 END ASC,
                    is_initial DESC,
                    started_date DESC,
                    id DESC
                """,
                (patient_id,),
            ).fetchall()
        ]
        visits = [
            _row_to_visit_dict(v)
            for v in conn.execute(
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
        ]

    active_count = sum(1 for c in complaints if c["status"] == "active")
    resolved_count = sum(1 for c in complaints if c["status"] == "resolved")
    return {
        "patient": dict(patient),
        "stats": {
            "visit_count": len(visits),
            "last_visit_date": visits[0]["visit_date"] if visits else "",
            "active_complaints": active_count,
            "resolved_complaints": resolved_count,
        },
        "complaints": complaints,
        "visits": visits,
    }


@app.post("/api/patients/{patient_id}/complaints", status_code=201)
def create_patient_complaint(patient_id: int, payload: ComplaintCreate):
    now = now_iso()
    started = (payload.started_date or "").strip() or date.today().isoformat()
    status = payload.status if payload.status in ("active", "resolved") else "active"
    resolved_date = payload.resolved_date.strip()
    if status == "resolved" and not resolved_date:
        resolved_date = date.today().isoformat()
    if status == "active":
        resolved_date = ""

    with get_connection() as conn:
        p = conn.execute("SELECT id FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="患者が見つかりません。")
        cur = conn.execute(
            """
            INSERT INTO patient_complaints (
                patient_id, title, is_initial, started_date, status, resolved_date, note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                patient_id,
                payload.title.strip(),
                1 if payload.is_initial else 0,
                started,
                status,
                resolved_date,
                payload.note.strip(),
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM patient_complaints WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@app.put("/api/complaints/{complaint_id}")
def update_patient_complaint(complaint_id: int, payload: ComplaintUpdate):
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM patient_complaints WHERE id = ?", (complaint_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="主訴レコードが見つかりません。")

        data = payload.model_dump(exclude_unset=True)
        if "is_initial" in data and data["is_initial"] is not None:
            data["is_initial"] = 1 if data["is_initial"] else 0

        new_status = data.get("status", existing["status"])
        if new_status == "resolved":
            if not (data.get("resolved_date") or existing["resolved_date"]):
                data["resolved_date"] = date.today().isoformat()
        elif new_status == "active":
            data["resolved_date"] = ""

        fields = []
        values: list[Any] = []
        for k, v in data.items():
            if v is not None:
                fields.append(f"{k} = ?")
                values.append(v.strip() if isinstance(v, str) else v)

        if fields:
            fields.append("updated_at = ?")
            values.append(now_iso())
            values.append(complaint_id)
            conn.execute(f"UPDATE patient_complaints SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()

        row = conn.execute("SELECT * FROM patient_complaints WHERE id = ?", (complaint_id,)).fetchone()
    return dict(row)


@app.delete("/api/complaints/{complaint_id}")
def delete_patient_complaint(complaint_id: int):
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM patient_complaints WHERE id = ?", (complaint_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="主訴レコードが見つかりません。")
        conn.execute("DELETE FROM patient_complaints WHERE id = ?", (complaint_id,))
        conn.commit()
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
# 施術一覧（日別・患者別）API
# =========================
@app.get("/api/visits")
def list_all_visits(
    date_from: str = Query(default="", description="開始日 YYYY-MM-DD"),
    date_to: str = Query(default="", description="終了日 YYYY-MM-DD"),
    patient_id: Optional[int] = Query(default=None, description="患者ID絞り込み"),
    status: str = Query(default="", description="ステータス絞り込み"),
    q: str = Query(default="", description="キーワード検索"),
):
    conditions: list[str] = []
    params: list[Any] = []

    if date_from.strip():
        conditions.append("v.visit_date >= ?")
        params.append(date_from.strip())
    if date_to.strip():
        conditions.append("v.visit_date <= ?")
        params.append(date_to.strip())
    if patient_id is not None:
        conditions.append("v.patient_id = ?")
        params.append(patient_id)
    if status.strip():
        conditions.append("v.status = ?")
        params.append(status.strip())
    if q.strip():
        kw = f"%{q.strip()}%"
        conditions.append(
            "(p.name LIKE ? OR p.kana LIKE ? OR p.patient_code LIKE ? OR v.symptoms LIKE ? OR v.treatment LIKE ?)"
        )
        params.extend([kw, kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT
                v.*,
                p.name AS patient_name,
                p.kana AS patient_kana,
                p.patient_code AS patient_code,
                (SELECT COUNT(*) FROM visit_media m WHERE m.visit_id = v.id AND m.media_type = 'audio') AS audio_count,
                (SELECT COUNT(*) FROM visit_media m WHERE m.visit_id = v.id AND m.media_type = 'photo') AS photo_count
            FROM visits v
            INNER JOIN patients p ON p.id = v.patient_id
            {where_sql}
            ORDER BY v.visit_date DESC, v.id DESC
            """,
            params,
        ).fetchall()

    return [_row_to_visit_dict(r) for r in rows]


# =========================
# 予約管理 & Googleカレンダー連携 API
# =========================
def _calc_end_time(visit_date: str, start_time: str, duration_minutes: int) -> str:
    try:
        dt = datetime.strptime(f"{visit_date} {start_time}", "%Y-%m-%d %H:%M")
        end_dt = dt + timedelta(minutes=duration_minutes)
        return end_dt.strftime("%H:%M")
    except ValueError:
        return start_time


def _build_gcal_url(appt: dict[str, Any], settings: dict[str, str]) -> str:
    clinic = settings.get("clinic_name") or "AKINU整体院"
    visit_date = (appt.get("visit_date") or "").replace("-", "")
    start_hhmm = (appt.get("start_time") or "10:00").replace(":", "")
    end_hhmm = (appt.get("end_time") or "11:00").replace(":", "")
    dates_param = f"{visit_date}T{start_hhmm}00/{visit_date}T{end_hhmm}00"

    title = f"【{clinic}】{appt.get('patient_name', '')} 様 施術"
    details_lines = [
        f"メニュー: {appt.get('menu') or '整体コース（60分）'}",
        f"所要時間: {appt.get('duration_minutes', 60)}分",
    ]
    if appt.get("memo"):
        details_lines.append(f"メモ: {appt['memo']}")
    if settings.get("therapist_name"):
        details_lines.append(f"担当: {settings['therapist_name']}")

    params = {
        "action": "TEMPLATE",
        "text": title,
        "dates": dates_param,
        "details": "\n".join(details_lines),
        "location": clinic,
        "ctz": "Asia/Tokyo",
    }
    cal_id = (settings.get("gcal_calendar_id") or "").strip()
    if cal_id and cal_id != "primary":
        params["src"] = cal_id
    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"


def _decorate_appointment(row: Any, settings: dict[str, str]) -> dict[str, Any]:
    d = dict(row)
    d["google_calendar_url"] = _build_gcal_url(d, settings)
    d["ics_url"] = f"/api/appointments/{d['id']}/ics"
    return d


@app.get("/api/appointments")
def list_appointments(
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
):
    conditions: list[str] = []
    params: list[Any] = []
    if date_from.strip():
        conditions.append("a.visit_date >= ?")
        params.append(date_from.strip())
    if date_to.strip():
        conditions.append("a.visit_date <= ?")
        params.append(date_to.strip())
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with get_connection() as conn:
        settings = get_settings_dict(conn)
        rows = conn.execute(
            f"""
            SELECT a.*, p.patient_code
            FROM appointments a
            LEFT JOIN patients p ON p.id = a.patient_id
            {where_sql}
            ORDER BY a.visit_date ASC, a.start_time ASC
            """,
            params,
        ).fetchall()
    return [_decorate_appointment(r, settings) for r in rows]


@app.post("/api/appointments", status_code=201)
def create_appointment(payload: AppointmentCreate):
    now = now_iso()
    with get_connection() as conn:
        settings = get_settings_dict(conn)
        default_dur = int(settings.get("gcal_default_duration_min") or "60")
        duration = payload.duration_minutes or default_dur
        end_time = (payload.end_time or "").strip() or _calc_end_time(
            payload.visit_date, payload.start_time, duration
        )

        patient_name = payload.patient_name.strip()
        if payload.patient_id:
            p = conn.execute("SELECT name FROM patients WHERE id = ?", (payload.patient_id,)).fetchone()
            if p and not patient_name:
                patient_name = p["name"]

        cur = conn.execute(
            """
            INSERT INTO appointments (
                patient_id, patient_name, visit_date, start_time, end_time,
                duration_minutes, menu, memo, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.patient_id,
                patient_name,
                payload.visit_date.strip(),
                payload.start_time.strip(),
                end_time,
                duration,
                payload.menu.strip(),
                payload.memo.strip(),
                payload.status.strip() or "scheduled",
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT a.*, p.patient_code
            FROM appointments a
            LEFT JOIN patients p ON p.id = a.patient_id
            WHERE a.id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()
    return _decorate_appointment(row, settings)


@app.put("/api/appointments/{appt_id}")
def update_appointment(appt_id: int, payload: AppointmentUpdate):
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="予約が見つかりません。")
        settings = get_settings_dict(conn)

        data = payload.model_dump(exclude_unset=True)
        # 開始時間または所要時間が変わって end_time 未指定なら自動再計算
        new_date = data.get("visit_date", existing["visit_date"])
        new_start = data.get("start_time", existing["start_time"])
        new_dur = data.get("duration_minutes", existing["duration_minutes"])
        if ("start_time" in data or "duration_minutes" in data or "visit_date" in data) and "end_time" not in data:
            data["end_time"] = _calc_end_time(new_date, new_start, int(new_dur))

        fields = []
        values: list[Any] = []
        for k, v in data.items():
            if v is not None:
                fields.append(f"{k} = ?")
                values.append(v.strip() if isinstance(v, str) else v)

        if fields:
            fields.append("updated_at = ?")
            values.append(now_iso())
            values.append(appt_id)
            conn.execute(f"UPDATE appointments SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()

        row = conn.execute(
            """
            SELECT a.*, p.patient_code
            FROM appointments a
            LEFT JOIN patients p ON p.id = a.patient_id
            WHERE a.id = ?
            """,
            (appt_id,),
        ).fetchone()
    return _decorate_appointment(row, settings)


@app.delete("/api/appointments/{appt_id}")
def delete_appointment(appt_id: int):
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM appointments WHERE id = ?", (appt_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="予約が見つかりません。")
        conn.execute("DELETE FROM appointments WHERE id = ?", (appt_id,))
        conn.commit()
    return {"deleted": True}


@app.get("/api/appointments/{appt_id}/ics")
def download_appointment_ics(appt_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="予約が見つかりません。")
        settings = get_settings_dict(conn)

    appt = dict(row)
    clinic = settings.get("clinic_name") or "AKINU整体院"
    d_str = appt["visit_date"].replace("-", "")
    s_str = appt["start_time"].replace(":", "") + "00"
    e_str = appt["end_time"].replace(":", "") + "00"
    desc = f"メニュー: {appt.get('menu', '')}\\nメモ: {appt.get('memo', '')}".replace("\n", "\\n")
    ics_content = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//AKINU Seitai//Appointment//JP",
            "BEGIN:VEVENT",
            f"UID:akinu-appt-{appt['id']}@local",
            f"DTSTART;TZID=Asia/Tokyo:{d_str}T{s_str}",
            f"DTEND;TZID=Asia/Tokyo:{d_str}T{e_str}",
            f"SUMMARY:【{clinic}】{appt['patient_name']} 様 施術",
            f"LOCATION:{clinic}",
            f"DESCRIPTION:{desc}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    return Response(
        content=ics_content.encode("utf-8"),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="appointment_{appt_id}.ics"'},
    )


# =========================
# マスターメンテ（DB閲覧専用）API
# =========================
MASTER_TABLE_LABELS = {
    "patients": "患者マスター（基本情報・初診時主訴・注意事項）",
    "patient_complaints": "患者別主訴経過マスター（継続中・解消日管理）",
    "visits": "施術記録マスター（AI整理・手直し・アドバイス表）",
    "visit_media": "メディアマスター（音声・写真ファイル参照）",
    "appointments": "予約マスター（Googleカレンダー連携・1時間枠）",
    "app_settings": "アプリ設定マスター（院情報・AI・Googleカレンダー設定）",
}


@app.get("/api/master/tables")
def list_master_tables():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name ASC
            """
        ).fetchall()
        result = []
        for r in rows:
            tname = r["name"]
            count = conn.execute(f'SELECT COUNT(*) AS cnt FROM "{tname}"').fetchone()["cnt"]
            cols = [c["name"] for c in conn.execute(f'PRAGMA table_info("{tname}")').fetchall()]
            result.append(
                {
                    "table_name": tname,
                    "label": MASTER_TABLE_LABELS.get(tname, tname),
                    "row_count": count,
                    "columns": cols,
                }
            )
    return result


@app.get("/api/master/tables/{table_name}")
def read_master_table(table_name: str, limit: int = Query(default=100, ge=1, le=500)):
    with get_connection() as conn:
        valid_tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if table_name not in valid_tables:
            raise HTTPException(status_code=404, detail=f"テーブル '{table_name}' は存在しません。")

        cols = [c["name"] for c in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()]
        order_col = "id DESC" if "id" in cols else "rowid DESC"
        rows = conn.execute(
            f'SELECT * FROM "{table_name}" ORDER BY {order_col} LIMIT ?', (limit,)
        ).fetchall()

        safe_rows = []
        for r in rows:
            d = dict(r)
            # セキュリティのため API キー類は閲覧画面でもマスク表示
            if table_name == "app_settings" and "api_key" in str(d.get("key", "")).lower():
                d["value"] = _mask_key(str(d.get("value", ""))) if d.get("value") else "（未設定）"
            safe_rows.append(d)

    return {
        "table_name": table_name,
        "label": MASTER_TABLE_LABELS.get(table_name, table_name),
        "columns": cols,
        "rows": safe_rows,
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
        "gcal_calendar_id": s.get("gcal_calendar_id", "primary"),
        "gcal_default_duration_min": s.get("gcal_default_duration_min", "60"),
        "gcal_embed_url": s.get("gcal_embed_url", ""),
        "gcal_auto_open_on_create": s.get("gcal_auto_open_on_create", "true"),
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
