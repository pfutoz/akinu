# AKINU整体院 カルテ＆AIアドバイス作成アプリ（Windows / Mac 両対応）

音声と写真から患者さんの現状を AI（Gemini / ChatGPT）で整理し、整体師が手直ししたうえで、患者さん向けの「最終アドバイス表」を作成・印刷できるローカル Web アプリです。

- **血圧管理は不要**なため除外し、整体の現場に特化した項目構成にしています。
- データはすべてお使いの PC 内（`data/` フォルダ）に保存されます。

---

## 目次

1. [画面イメージ](#screenshots)
2. [Mac ユーザー向け：かんたんインストール方法](#mac-install)
3. [Windows ユーザー向け：はじめ方](#windows-install)
4. [Claude を使っている方向け：自分の開発環境に取り込む方法](#claude-setup)
5. [AI API キーの設定方法（Gemini / ChatGPT 両対応）](#api-key-setup)
6. [データの保存場所とバックアップ移行（Windows ⇔ Mac）](#backup)

---

<a id="screenshots"></a>
## 画面イメージ

### 1. 患者一覧・検索画面
患者番号・氏名・フリガナ・主訴からすぐに検索できます。
![患者一覧画面](docs/screenshots/01_patients.png)

### 1.5 患者サマリー画面（初診時の主訴・主訴の継続／解消トラッカー）
初診時の主訴を原点として固定保持しつつ、通院中に変化する主訴を「継続中」と「〇月●日 解消」で管理できます。
![患者サマリー画面](docs/screenshots/09_patient_summary.png)

### 2. Step 1：音声と写真の取り込み
マイク録音（Chrome / Edge / Mac Safari 対応）や音声ファイル、姿勢・施術前後の写真を取り込み、AI に現状整理を依頼します。
![Step 1 音声・写真取り込み](docs/screenshots/02_step1_input.png)

### 3. Step 2：AI 整理結果の確認・手直し
AI が文字化・整理したカルテ項目を整体師の目で自由に手直しし、確定内容をもとに最終アドバイス表を作成します。
![Step 2 AI整理結果の確認・手直し](docs/screenshots/03_step2_edit.png)

### 4. Step 3：最終アドバイス表（A4 印刷 / PDF 保存 / LINE 用コピー）
手直し後の内容から患者さん向けのアドバイス表を自動作成します。シート上の文章は直接クリックして微調整でき、そのまま A4 印刷や LINE 用コピーが可能です。
![Step 3 最終アドバイス表](docs/screenshots/04_step3_advice.png)

### 5. 施術一覧（日別・患者別）
日付ごと・患者ごとに過去の施術記録を横断検索・絞り込みでき、クリックで該当カルテへすぐ移動できます。
![施術一覧画面](docs/screenshots/06_visits_overview.png)

### 6. 予約管理画面（Google カレンダー連携・基本 1 時間）
基本施術時間 60 分（1時間）で自動計算し、ワンクリックで Google カレンダーへ登録・施術記録を開始できます。
![予約管理画面](docs/screenshots/07_appointments.png)

### 7. マスターメンテ画面（DB 閲覧専用）
SQLite 内の各テーブルと登録データを読み取り専用で確認できます（API キーはマスク表示）。
![マスターメンテ画面](docs/screenshots/08_master.png)

### 8. 設定・バックアップ画面（3タブ分離・Gemini / ChatGPT / Google カレンダー）
AI・院情報設定、Google カレンダー連携、バックアップ・復元をタブごとに整理して管理できます。
![設定・バックアップ画面](docs/screenshots/05_settings.png)

> 詳細な全体設計書・変更履歴は [docs/SYSTEM_SPEC.md](docs/SYSTEM_SPEC.md) にまとめています。

---

<a id="mac-install"></a>
## Mac ユーザー向け：かんたんインストール方法

### 方法 1（一番かんたん・1行コマンド）
Mac の「ターミナル」を開いて、以下をそのままコピー＆ペーストして Enter を押すだけです。  
ダウンロード・環境構築・デスクトップへの「**AKINU整体院を起動.command**」作成・アプリ起動まで全自動で行われます。

```bash
curl -fsSL https://raw.githubusercontent.com/pfutoz/akinu/main/install_mac.sh | bash
```

> ※リポジトリが Private（非公開）の場合は、以下のコマンドを実行してください：
> ```bash
> git clone https://github.com/pfutoz/akinu.git ~/Desktop/akinu && bash ~/Desktop/akinu/install_mac.sh
> ```

### 方法 2（ZIP 等でフォルダをダウンロードした場合）
1. ターミナルでフォルダに移動し、一度だけ `chmod +x 初回セットアップ.command 起動.command` を実行します。
2. **`起動.command`** をダブルクリックします（初回は自動でセットアップが走り、完了後にブラウザが開きます）。

---

<a id="windows-install"></a>
## Windows ユーザー向け：はじめ方

1. **`初回セットアップ.bat`** をダブルクリックします（初回のみ・数分かかります）。
2. **`起動.bat`** をダブルクリックすると、ブラウザが自動で開きアプリが使えます（URL: `http://127.0.0.1:8000`）。
3. 終了するときは、開いている黒いウィンドウ（コマンドプロンプト）を閉じてください。

---

<a id="claude-setup"></a>
## Claude を使っている方向け：自分の開発環境に取り込む方法

Claude（**Claude Code** または **Claude デスクトップ / Web 版**）を使って、このアプリを自分好みにカスタマイズ・機能追加する手順です。

### A. Claude Code（ターミナル版 / VS Code / デスクトップアプリ）を使う場合【おすすめ】

1. **リポジトリを自分の PC へ取り込む**
   ターミナル（Mac）または PowerShell（Windows）で以下を実行します：
   ```bash
   git clone https://github.com/pfutoz/akinu.git ~/Desktop/akinu
   cd ~/Desktop/akinu
   ```
   *(自分の GitHub アカウントで管理したい場合は、先に GitHub 右上の **Fork** ボタンでフォークしてから、自分のフォーク先 URL を `git clone` してください)*

2. **ローカルで一度動く状態にする**
   - Mac: `bash install_mac.sh`（または `初回セットアップ.command` をダブルクリック）
   - Windows: `初回セットアップ.bat` をダブルクリック

3. **Claude Code を起動する**
   - **ターミナル版**: `cd ~/Desktop/akinu` の状態で `claude` と入力して起動
   - **Claude Code デスクトップ / VS Code**: 「フォルダを開く（Open Folder）」から `akinu` フォルダを選択

4. **最初に Claude へ送るおすすめプロンプト**
   ```text
   このリポジトリ（AKINU整体院カルテ＆AIアドバイスアプリ）の構成を読み込んで把握してください。
   まずは動かせる状態を確認し、その後で機能追加やデザイン調整をお願いしたいです。
   変更するときは既存の機能を壊さないようにし、最後に pytest でテストも実行してください。
   ```

### B. Claude（Web 版 / デスクトップのチャット画面）を使う場合

1. **GitHub 連携を使う場合（Claude Pro / Team 等）**
   - Claude の「**Projects（プロジェクト）**」を新規作成します。
   - プロジェクトの知識（Knowledge）から **GitHub 連携** を選び、`pfutoz/akinu` リポジトリを追加します。
   - チャットで「`static/index.html` のアドバイス表に次回予約日欄を追加したい」のように相談すると、リポジトリ全体を踏まえた修正コードを提案してもらえます。

2. **ZIP ダウンロードで取り込む場合**
   - GitHub ページの緑色ボタン **「<> Code」→「Download ZIP」** でパソコンに保存して解凍します。
   - 変更したいファイル（画面なら `static/`、AI や保存処理なら `app/`）を Claude のチャットへドラッグ＆ドロップして修正を依頼してください。

### カスタマイズ時のポイント
- **ファイル構成**:
  - `app/main.py`: サーバー・API 本体
  - `app/ai_service.py`: Gemini / ChatGPT のプロンプトと解析処理（**AI の出力内容や口調を変えたいときはここ**）
  - `app/database.py`: SQLite データベース定義
  - `static/index.html` / `styles.css` / `app.js`: 画面と A4 アドバイス表のデザイン
  - `tests/test_api.py`: 自動テスト（`.venv/bin/python -m pytest` または `.venv\Scripts\python.exe -m pytest` で実行）
- **注意点**: 実際の患者データや API キーを登録したあとに GitHub へ `git push` する場合は、`data/seitai.db` に個人情報が含まれるため、リポジトリを **Private（非公開）** にするか `.gitignore` に `data/` を追加してください。

---

<a id="api-key-setup"></a>
## AI API キーの設定方法（Gemini / ChatGPT 両対応）

1. アプリ左メニューの **「設定・バックアップ」** を開きます。
2. 使用する AI（**Google Gemini** または **ChatGPT (OpenAI)**）を選び、それぞれの API キーを入力して保存します。
   - Gemini API キー: [Google AI Studio](https://aistudio.google.com/apikey)
   - OpenAI (ChatGPT) API キー: [OpenAI Platform](https://platform.openai.com/api-keys)
3. API キー未設定の状態でも、画面操作を試せる **デモモード** で全機能をお試しいただけます。

> **プライバシー配慮**: AI に送信するのは音声・写真・症状メモ等の施術情報のみです。患者さんの氏名・フリガナ・電話番号などの個人識別情報は送信しません。

---

<a id="backup"></a>
## データの保存場所とバックアップ移行（Windows ⇔ Mac）

- データベース: `data/seitai.db`
- 音声・写真ファイル: `data/media/`
- アプリ内の **「設定・バックアップ」** から、データベースと音声・写真をまとめた ZIP ファイルを作成・復元できます。
- Windows で作成したバックアップ ZIP は、そのまま Mac 版の「復元」から読み込むことができます（逆も同様）。
