#!/bin/bash
set -e
cd "$(dirname "$0")"

if [ ! -f ".venv/bin/python" ]; then
  echo "初回セットアップが完了していません。自動でセットアップを開始します..."
  ./初回セットアップ.command
fi

echo "=========================================="
echo " AKINU整体院 カルテ＆AIアドバイスアプリを起動中..."
echo " 終了するには Control + C を押すか、このウィンドウを閉じてください。"
echo "=========================================="
echo ""

(sleep 2 && open "http://127.0.0.1:8000") &
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
