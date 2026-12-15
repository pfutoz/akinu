#!/bin/bash
set -e
cd "$(dirname "$0")"

echo "=========================================="
echo " AKINU整体院 カルテ＆AIアドバイスアプリ"
echo " 初回セットアップ (Mac)"
echo "=========================================="
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo "[エラー] python3 が見つかりません。"
  echo "https://www.python.org/downloads/macos/ から Python 3.10 以上をインストールしてください。"
  read -p "Enterキーで終了..."
  exit 1
fi

if [ ! -f ".venv/bin/python" ]; then
  echo "[1/2] Mac用の仮想環境 (.venv) を作成しています..."
  rm -rf .venv
  python3 -m venv .venv
else
  echo "[1/2] 仮想環境 (.venv) は既に存在します。"
fi

echo "[2/2] 必要なライブラリをインストールしています..."
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo ""
echo "=========================================="
echo " セットアップが完了しました！"
echo " 次は「起動.command」をダブルクリックしてください。"
echo "=========================================="
read -p "Enterキーで終了..."
