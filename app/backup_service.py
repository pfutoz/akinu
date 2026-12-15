from __future__ import annotations

import io
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from .database import ensure_directories, get_backup_dir, get_data_dir, get_db_path, get_media_dir, init_db


def create_backup_zip_bytes() -> tuple[bytes, str]:
    """SQLite DB と media/ フォルダを OS 非依存パス（POSIX形式）で ZIP 化する。"""
    ensure_directories()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"seitai_backup_{timestamp}.zip"

    buf = io.BytesIO()
    db_path = get_db_path()
    media_dir = get_media_dir()

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if db_path.exists():
            zf.write(db_path, arcname="seitai.db")
        if media_dir.exists():
            for file_path in sorted(media_dir.rglob("*")):
                if file_path.is_file():
                    rel = file_path.relative_to(get_data_dir()).as_posix()
                    zf.write(file_path, arcname=rel)

    return buf.getvalue(), filename


def restore_backup_zip_bytes(zip_bytes: bytes) -> dict[str, str]:
    """
    バックアップ ZIP を検証し、現在のデータを退避したうえで安全に復元する。
    Windows / Mac 間のバックアップ移行に対応。
    """
    ensure_directories()
    buf = io.BytesIO(zip_bytes)

    if not zipfile.is_zipfile(buf):
        raise ValueError("有効な ZIP ファイルではありません。")

    buf.seek(0)
    with zipfile.ZipFile(buf, "r") as zf:
        names = zf.namelist()
        if "seitai.db" not in names:
            raise ValueError("バックアップ内に seitai.db が見つかりません。")

        # パストラバーサル検証
        for name in names:
            norm = Path(name)
            if norm.is_absolute() or ".." in norm.parts:
                raise ValueError(f"不正なファイルパスが含まれています: {name}")

        # 復元前に現在のデータを自動退避
        pre_bytes, _ = create_backup_zip_bytes()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safety_path = get_backup_dir() / f"pre_restore_{ts}.zip"
        safety_path.write_bytes(pre_bytes)

        data_dir = get_data_dir()
        media_dir = get_media_dir()
        if media_dir.exists():
            shutil.rmtree(media_dir)
        media_dir.mkdir(parents=True, exist_ok=True)

        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (data_dir / info.filename).resolve()
            if not str(target).startswith(str(data_dir.resolve())):
                raise ValueError("展開先パスが不正です。")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    init_db()
    return {
        "status": "restored",
        "safety_backup": safety_path.name,
    }

