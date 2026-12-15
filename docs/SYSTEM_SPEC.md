# AKINU整体院 カルテ＆AIアドバイス作成アプリ 総合設計書・変更履歴

> 当初の実装計画（Implementation Plan）と、その後に追加・修正したすべての機能・UI改善を 1 つに統合した最新仕様書です。

---

## 1. プロジェクトの目的と基本方針

Windows・Mac のどちらでもローカル完結で動作する、**AKINU整体院** 向けの電子カルテ＆AIアドバイス作成アプリです。

- **血圧管理の除外**: 整体院の現場で不要な血圧管理項目は、画面・データベースともに完全に除外。
- **最重要コアワークフロー（音声＋写真 → AI整理 → 手直し → AIアドバイス表）**:
  1. マイク録音／音声ファイル＋姿勢・患部の写真（複数枚）を取り込む
  2. **AI 処理①**（Gemini / ChatGPT）で文字起こし＆カルテ現状整理を画面へ出力
  3. 整体師が画面上の文言を確認・手直し
  4. 手直し後の確定文言を **AI 処理②** に渡し、患者さん向けの **A4 最終アドバイス表** を生成・出力（印刷／PDF保存／LINE用コピー）
- **クロスプラットフォーム（Windows / Mac 両対応）**:
  - Windows 用 `.bat`、Mac 用 `.command`、および Mac ワンライナーインストーラー `install_mac.sh` を完備。
  - パス管理を POSIX 相対パスに統一し、Windows ⇔ Mac 間でバックアップ ZIP を相互復元可能。
  - ブラウザ録音は Chrome/Edge（`audio/webm`）と Mac Safari（`audio/mp4`）の両方に自動対応。
- **プライバシー保護**: AI へ送信するデータに患者の氏名・フリガナ・電話番号は一切含めません。

```mermaid
flowchart LR
    A["Step 1: 入力\n音声録音/ファイル\n写真(複数枚)・メモ"] --> B["AI処理①\nGemini / ChatGPT\n文字化＆現状整理"]
    B --> C["Step 2: 画面出力＆手直し\n整体師が文言を確認・修正\nカルテ保存"]
    C --> D["AI処理②\nGemini / ChatGPT\n確定文言からアドバイス生成"]
    D --> E["Step 3: アドバイス表出力\nA4印刷 / PDF保存\nLINE・メール用コピー"]
```

---

## 2. システム構成・技術スタック

| 項目 | 選定技術 | 備考 |
| :--- | :--- | :--- |
| **動作環境** | Windows / Mac ローカル Web アプリ (`http://127.0.0.1:8000`) | サーバー契約不要。院内 PC で完結 |
| **バックエンド** | Python 3.10+ / FastAPI / Uvicorn | REST API・静的配信・マルチパート処理 |
| **AI 連携** | Google Gemini (`google-genai`) / ChatGPT (`openai`) | 設定画面で切り替え可能。未設定時はデモモード |
| **データベース** | SQLite (`data/seitai.db`) | 単一ファイル。Windows / Mac 間完全互換 |
| **メディア保存** | `data/media/` | 音声・写真を相対パス（`/`区切り）で保存 |
| **フロントエンド** | HTML + CSS + Vanilla JavaScript | ビルド不要・統一ミニマル SVG アイコン・A4印刷用 CSS |
| **予約カレンダー** | 週間スケジュールボード + Google カレンダー連携 | 基本 1 時間（60分）自動計算・ワンクリック登録・埋め込み表示・`.ics` 出力 |

---

## 3. データベース設計（SQLite）

```mermaid
erDiagram
    patients ||--o{ visits : has
    visits ||--o{ visit_media : has
    patients ||--o{ appointments : books

    patients {
        int id PK
        string patient_code "患者番号 (例: P-0001)"
        string name "氏名"
        string kana "フリガナ"
        string birth_date "生年月日"
        string gender "性別"
        string phone "電話番号"
        string first_visit_date "初回来院日"
        text chief_complaint "主訴"
        text medical_history "既往歴"
        text precautions "注意事項"
    }

    visits {
        int id PK
        int patient_id FK
        string visit_date "施術日"
        string status "draft / analyzed / edited / completed"
        text raw_memo "整体師メモ"
        text transcript "AI文字起こし"
        text symptoms "今回の症状 (編集可)"
        text posture_findings "写真・姿勢の所見 (編集可)"
        text before_condition "施術前の状態 (編集可)"
        text treatment "施術内容 (編集可)"
        text after_condition "施術後の状態 (編集可)"
        text therapist_notes "整体師の補足・次回方針 (編集可)"
        text ai_raw_analysis_json "AI初回整理の元データ"
        text advice_json "最終アドバイス表 (JSON)"
    }

    visit_media {
        int id PK
        int visit_id FK
        string media_type "audio / photo"
        string tag "posture_front / posture_side / posture_back / before / after / voice / other"
        string file_path "POSIX相対パス"
        string mime_type "MIMEタイプ"
        string original_name "元ファイル名"
    }

    appointments {
        int id PK
        int patient_id FK "任意 (新規手入力も可)"
        string patient_name "予約者名"
        string visit_date "予約日"
        string start_time "開始時刻 (HH:MM)"
        string end_time "終了時刻 (基本+60分自動計算)"
        int duration_minutes "所要時間 (標準60分)"
        string menu "施術メニュー"
        text memo "予約メモ"
        string status "scheduled / visited / cancelled"
    }

    app_settings {
        string key PK "設定キー (院名・AI・Googleカレンダー設定)"
        string value "設定値"
    }
```

---

## 4. 画面構成（全 5 メインメニュー＋施術ワークフロー）

1. **患者一覧・検索**
   - 患者番号・氏名・フリガナ・主訴での即時検索、新規患者登録、サンプル患者投入。
   - 患者カルテ詳細画面では主訴・既往歴・注意事項と施術履歴タイムラインを表示。
2. **施術記録＆AIアドバイス作成（3ステップ画面）**
   - **Step 1**: マイク録音／音声ファイル選択、姿勢・施術前後の写真アップロード／Webカメラ撮影、補足メモ → AI 現状整理。
   - **Step 2**: AI 整理結果の確認・整体師による手直し＆保存 → 最終アドバイス表 AI 生成。
   - **Step 3**: 患者さんお渡し用 A4 アドバイスシート（画面上で直接微調整可・写真掲載 ON/OFF・A4 印刷/PDF 保存・LINE 用テキストコピー）。
3. **施術一覧（日別・患者別）**
   - 「日別一覧」「患者別一覧」のワンクリック切り替え、期間・キーワード・ステータス絞り込み、行クリックで該当施術エディタへ即ジャンプ。
4. **予約管理（Google カレンダー連携・基本 1 時間）**
   - 月〜日の週間予約ボード、開始時刻から自動で **+60分（1時間）** の終了時刻を計算。
   - ワンクリックで Google カレンダー予定作成画面を開く連携、`.ics` ダウンロード、Google カレンダー本体埋め込み表示。
   - 予約カードからワンクリックで **「来院済にして施術記録を開始」** に対応。
5. **マスターメンテ（DB 閲覧専用）**
   - SQLite 内の全テーブル（`patients`, `visits`, `visit_media`, `appointments`, `app_settings`）の件数・カラム・最新100件を安全に閲覧（読み取り専用・API キーはマスク表示）。
6. **設定・バックアップ（3タブ分離構成）**
   - **タブ 1「AI・院情報設定」**: Gemini / ChatGPT 切り替え、API キー・モデル設定、院名（AKINU整体院）・担当者名・連絡先。
   - **タブ 2「Googleカレンダー連携」**: カレンダー ID、基本施術時間（60分）、予約保存時の自動オープン ON/OFF、埋め込み URL（ID からの自動生成付き）。
   - **タブ 3「バックアップ・復元」**: DB＋音声・写真の一括 ZIP ダウンロードおよび安全退避付き復元。

---

## 5. 当初計画からの変更・追加履歴（Changelog）

| 段階 | 内容 | 対象ファイル |
| :--- | :--- | :--- |
| **初期計画** | Windows 向けローカル整体カルテアプリ（血圧除外・音声＋写真→AI整理→手直し→アドバイス表・Gemini API）として設計・実装 | `app/*`, `static/*`, `初回セットアップ.bat`, `起動.bat` |
| **追加① Mac 両対応** | Mac 用 `.command` 起動スクリプト、Safari 録音（`audio/mp4`）対応、OS 非依存パス管理を追加 | `初回セットアップ.command`, `起動.command`, `static/app.js` |
| **追加② AI 両対応** | Gemini API に加え **ChatGPT（OpenAI: Whisper + GPT Vision）** にも対応し、設定画面で切り替え可能に拡張 | `requirements.txt`, `app/ai_service.py`, `app/main.py`, `static/*` |
| **変更③ 院名変更** | デフォルト院名・画面タイトル・保存済み設定を **「AKINU整体院」** に統一 | `app/database.py`, `static/index.html`, `data/seitai.db` |
| **追加④ GitHub & Mac インストーラー** | `https://github.com/pfutoz/akinu` へ公開。Mac 1行インストーラー `install_mac.sh`、`.gitattributes`（LF保証）、実行権限（`+x`）を追加 | `install_mac.sh`, `.gitattributes`, `.gitignore`, `README.md` |
| **追加⑤ README 充実** | 画面スクリーンショット、目次（アンカーリンク）、Claude（Claude Code / Claude Desktop）向け取り込み手順を追加 | `README.md`, `docs/screenshots/*.png` |
| **追加⑥ 新業務機能 3 種** | **マスターメンテ（DB閲覧専用）**、**患者別・日別施術一覧**、**予約管理（Googleカレンダー連携・基本1時間）** を実装 | `app/database.py`, `app/schemas.py`, `app/main.py`, `static/*`, `tests/test_api.py` |
| **変更⑦ UI 整理＆アイコン刷新** | Google カレンダー設定を「設定・バックアップ」へ移動し **3タブ分離**。アプリ全体の絵文字を統一ミニマル **SVG アイコン** へ刷新 | `static/index.html`, `static/styles.css`, `static/app.js` |
| **追加⑧ 患者サマリー＆主訴経過管理** | 患者カルテから開ける **患者サマリー画面** と `patient_complaints` テーブルを追加。初診時の主訴を固定保持しつつ、主訴の「継続中 ⇔ 〇月●日 解消」・新規主訴追加を管理 | `app/database.py`, `app/schemas.py`, `app/main.py`, `static/*`, `tests/test_api.py` |

---

## 6. 検証結果（Automated Tests）

`tests/test_api.py` にて全 5 テストスイートを実行し、すべて **PASSED** を確認済みです：

```bash
.\.venv\Scripts\python.exe -m pytest -v
```

1. `test_patient_crud_and_no_blood_pressure` — 患者 CRUD・検索・血圧項目が存在しないことの確認
2. `test_core_ai_workflow_and_media` — 音声・写真アップロード → AI 現状整理 → 手直し → 最終アドバイス表生成
3. `test_settings_gemini_and_openai_switch` — Gemini / OpenAI 切り替え＆API キー保存・マスク確認
4. `test_backup_export_and_restore` — ZIP バックアップ出力および復元確認
5. `test_visits_overview_appointments_and_master_db` — 日別/患者別施術一覧、予約1時間自動計算＆GoogleカレンダーURL・ICS生成、DBマスター閲覧＆APIキーマスク確認

