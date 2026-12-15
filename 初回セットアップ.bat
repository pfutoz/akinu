@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================
echo  整体院カルテ＆AIアドバイスアプリ
echo  初回セットアップ (Windows)
echo ==========================================
echo.

where python >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
    echo [エラー] Python が見つかりません。
    echo https://www.python.org/ から Python 3.10 以上をインストールしてください。
    pause
    exit /b 1
)

if not exist ".venv" (
    echo [1/2] 仮想環境 (.venv) を作成しています...
    python -m venv .venv
    if %ERRORLEVEL% NEQ 0 (
        echo [エラー] 仮想環境の作成に失敗しました。
        pause
        exit /b 1
    )
) else (
    echo [1/2] 仮想環境 (.venv) は既に存在します。
)

echo [2/2] 必要なライブラリをインストールしています...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
    echo [エラー] ライブラリのインストールに失敗しました。
    pause
    exit /b 1
)

echo.
echo ==========================================
echo  セットアップが完了しました！
echo  次は「起動.bat」をダブルクリックしてアプリを起動してください。
echo ==========================================
pause

