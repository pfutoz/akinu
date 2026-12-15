#!/bin/bash
set -e

echo "=============================================="
echo "  AKINU整体院 カルテ＆AIアドバイスアプリ"
echo "  Mac かんたんインストーラー"
echo "=============================================="
echo ""

INSTALL_DIR="$HOME/Desktop/akinu"
REPO_URL="https://github.com/pfutoz/akinu.git"

# 1. Python 3 チェック
if ! command -v python3 >/dev/null 2>&1; then
  echo "[案内] Python 3 が見つかりませんでした。"
  echo "先に https://www.python.org/downloads/macos/ から Python 3 をインストールしてから、もう一度実行してください。"
  exit 1
fi

# 2. リポジトリ取得（すでにフォルダ内にいる場合はそれを使う）
if [ -f "./requirements.txt" ] && [ -d "./app" ]; then
  INSTALL_DIR="$(pwd)"
  echo "[1/4] 現在のフォルダを使用します: $INSTALL_DIR"
else
  echo "[1/4] アプリをデスクトップへダウンロードしています ($INSTALL_DIR)..."
  if [ -d "$INSTALL_DIR/.git" ]; then
    git -C "$INSTALL_DIR" pull --ff-only || true
  else
    git clone "$REPO_URL" "$INSTALL_DIR"
  fi
fi

cd "$INSTALL_DIR"

# 3. 実行権限付与 & 仮想環境セットアップ
echo "[2/4] 起動スクリプトに実行権限を設定しています..."
chmod +x 初回セットアップ.command 起動.command install_mac.sh 2>/dev/null || true

echo "[3/4] Mac専用の Python 仮想環境 (.venv) とライブラリを構築しています..."
if [ ! -f ".venv/bin/python" ]; then
  rm -rf .venv
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

# 4. デスクトップにわかりやすい起動ショートカットを作成
SHORTCUT="$HOME/Desktop/AKINU整体院を起動.command"
cat <<EOF > "$SHORTCUT"
#!/bin/bash
cd "$INSTALL_DIR"
./起動.command
EOF
chmod +x "$SHORTCUT"

echo "[4/4] デスクトップに「AKINU整体院を起動.command」を作成しました！"
echo ""
echo "=============================================="
echo "  インストール完了！アプリを起動します..."
echo "=============================================="
exec ./起動.command

