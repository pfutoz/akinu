from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    custom = os.environ.get("SEITAI_DATA_DIR")
    if custom:
        return Path(custom).resolve()
    return BASE_DIR / "data"


def get_db_path() -> Path:
    return get_data_dir() / "seitai.db"


def get_media_dir() -> Path:
    return get_data_dir() / "media"


def get_backup_dir() -> Path:
    return get_data_dir() / "backups"


def ensure_directories() -> None:
    get_data_dir().mkdir(parents=True, exist_ok=True)
    get_media_dir().mkdir(parents=True, exist_ok=True)
    get_backup_dir().mkdir(parents=True, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    ensure_directories()
    conn = sqlite3.connect(get_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


DEFAULT_SETTINGS: dict[str, str] = {
    "clinic_name": "AKINU整体院",
    "therapist_name": "",
    "clinic_contact": "",
    "ai_provider": "gemini",
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "openai_api_key": "",
    "openai_model": "gpt-4o-mini",
    "gcal_calendar_id": "primary",
    "gcal_default_duration_min": "60",
    "gcal_embed_url": "",
    "gcal_auto_open_on_create": "true",
}


def init_db() -> None:
    ensure_directories()
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS patients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                kana TEXT DEFAULT '',
                birth_date TEXT DEFAULT '',
                gender TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                first_visit_date TEXT DEFAULT '',
                chief_complaint TEXT DEFAULT '',
                medical_history TEXT DEFAULT '',
                precautions TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id INTEGER NOT NULL,
                visit_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                raw_memo TEXT DEFAULT '',
                transcript TEXT DEFAULT '',
                symptoms TEXT DEFAULT '',
                posture_findings TEXT DEFAULT '',
                before_condition TEXT DEFAULT '',
                treatment TEXT DEFAULT '',
                after_condition TEXT DEFAULT '',
                therapist_notes TEXT DEFAULT '',
                ai_raw_analysis_json TEXT DEFAULT '',
                advice_json TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS visit_media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visit_id INTEGER NOT NULL,
                media_type TEXT NOT NULL,
                tag TEXT DEFAULT 'other',
                file_path TEXT NOT NULL,
                mime_type TEXT DEFAULT '',
                original_name TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (visit_id) REFERENCES visits(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id INTEGER,
                patient_name TEXT NOT NULL,
                visit_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL DEFAULT 60,
                menu TEXT DEFAULT '整体コース（60分）',
                memo TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'scheduled',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS patient_complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                is_initial INTEGER NOT NULL DEFAULT 0,
                started_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                resolved_date TEXT DEFAULT '',
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            """
        )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.commit()


def generate_next_patient_code(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT MAX(id) AS max_id FROM patients").fetchone()
    next_num = (row["max_id"] or 0) + 1
    while True:
        code = f"P-{next_num:04d}"
        exists = conn.execute(
            "SELECT 1 FROM patients WHERE patient_code = ?", (code,)
        ).fetchone()
        if not exists:
            return code
        next_num += 1


def get_settings_dict(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    result = dict(DEFAULT_SETTINGS)
    for r in rows:
        result[r["key"]] = r["value"]
    return result


def seed_sample_data() -> dict[str, Any]:
    """動作確認用の架空サンプル患者と施術履歴を投入する。"""
    now = now_iso()
    created_patients = 0
    with get_connection() as conn:
        samples = [
            {
                "name": "山田 花子",
                "kana": "ヤマダ ハナコ",
                "birth_date": "1982-05-14",
                "gender": "女性",
                "phone": "090-1234-5678",
                "first_visit_date": "2026-11-10",
                "chief_complaint": "慢性的な右肩のハリとデスクワーク後の首こり",
                "medical_history": "特記事項なし",
                "precautions": "強い圧は苦手。うつ伏せは長時間が少しつらい。",
            },
            {
                "name": "佐藤 健一",
                "kana": "サトウ ケンイチ",
                "birth_date": "1974-09-22",
                "gender": "男性",
                "phone": "080-2345-6789",
                "first_visit_date": "2026-12-01",
                "chief_complaint": "朝の起き上がり時の腰の重だるさ・前屈時の張り",
                "medical_history": "5年前に軽度のぎっくり腰",
                "precautions": "左膝に古傷があるため正座姿勢は避ける。",
            },
        ]

        for s in samples:
            exists = conn.execute(
                "SELECT id FROM patients WHERE name = ? AND phone = ?",
                (s["name"], s["phone"]),
            ).fetchone()
            if exists:
                continue
            code = generate_next_patient_code(conn)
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
                    s["name"],
                    s["kana"],
                    s["birth_date"],
                    s["gender"],
                    s["phone"],
                    s["first_visit_date"],
                    s["chief_complaint"],
                    s["medical_history"],
                    s["precautions"],
                    now,
                    now,
                ),
            )
            patient_id = cur.lastrowid
            created_patients += 1

            if s["name"] == "山田 花子":
                conn.execute(
                    """
                    INSERT INTO visits (
                        patient_id, visit_date, status, raw_memo, transcript,
                        symptoms, posture_findings, before_condition, treatment,
                        after_condition, therapist_notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        patient_id,
                        "2026-12-01",
                        "completed",
                        "右肩の挙上制限あり。巻き肩傾向。",
                        "今日は右肩の張りが強く、パソコン作業のあとに首の付け根まで重だるさが出るとのこと。肩甲骨まわりを中心にほぐし、胸郭のストレッチを実施。施術後は腕の上げやすさが改善。",
                        "右肩〜首の付け根にかけての強いハリ感。夕方に悪化。",
                        "立位側面で頭部前方位と右肩の巻き込みを確認。肩甲骨の外転・挙上がやや強い。",
                        "右腕の挙上は耳の少し手前でつっぱり感あり。僧帽筋上部と小胸筋に硬さ。",
                        "肩甲骨はがし、小胸筋・前鋸筋のリリース、頸部周囲の筋膜調整を実施。",
                        "右腕の挙上がスムーズになり、首の回旋可動域も左右差が減少。",
                        "次回は1週間後に来院予定。デスク作業中の1時間ごとの胸開きストレッチを継続。",
                        now,
                        now,
                    ),
                )
        conn.commit()
    return {"created_patients": created_patients}
