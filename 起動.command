#!/bin/bash
set -e
cd "$(dirname "$0")"

if [ ! -f ".venv/bin/python" ]; then
  echo "初回セットアップが完了していません。"
  echo "先に「初回セットアップ.command」を実行してください。"
  read -p "Enterキーで終了..."
  exit 1
fi

echo "=========================================="
echo " 整体院カルテ＆AIアドバイスアプリを起動中..."
echo " 終了するには Control + C を押すか、このウィンドウを閉じてください。"
echo "=========================================="
echo ""

(sleep 2 && open "http://127.0.0.1:8000") &
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

