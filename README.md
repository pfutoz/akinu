# AKINU整体院 カルテ＆AIアドバイス作成アプリ（Windows / Mac 両対応）

音声と写真から患者さんの現状を AI（Gemini / ChatGPT）で整理し、整体師が手直ししたうえで、患者さん向けの「最終アドバイス表」を作成・印刷できるローカル Web アプリです。

- **血圧管理は不要**なため除外し、整体の現場に特化した項目構成にしています。
- データはすべてお使いの PC 内（`data/` フォルダ）に保存されます。

---

## Mac ユーザー向け：かんたんインストール方法

### 方法 1（一番かんたん・1行コマンド）
Mac の「ターミナル」を開いて、以下をそのままコピー＆ペーストして Enter を押すだけです。  
ダウンロード・環境構築・デスクトップへの「**AKINU整体院を起動.command**」作成・アプリ起動まで全自動で行われます。

```bash
curl -fsSL https://raw.githubusercontent.com/pfutoz/akinu/main/install_mac.sh | bash
```

> ※リポジトリが Private（非公開）の場合は、以下の2行を実行してください：
> ```bash
> git clone https://github.com/pfutoz/akinu.git ~/Desktop/akinu
> bash ~/Desktop/akinu/install_mac.sh
> ```

### 方法 2（フォルダをダウンロードした場合）
1. ターミナルでフォルダに移動し、一度だけ `chmod +x 初回セットアップ.command 起動.command` を実行します。
2. **`起動.command`** をダブルクリックします（初回は自動でセットアップが走り、完了後にブラウザが開きます）。

---

## Windows ユーザー向け：はじめ方

1. **`初回セットアップ.bat`** をダブルクリックします（初回のみ・数分かかります）。
2. **`起動.bat`** をダブルクリックすると、ブラウザが自動で開きアプリが使えます（URL: `http://127.0.0.1:8000`）。
3. 終了するときは、開いている黒いウィンドウ（コマンドプロンプト）を閉じてください。

---

## AI API キーの設定方法（Gemini / ChatGPT 両対応）

1. アプリ左メニューの **「設定・バックアップ」** を開きます。
2. 使用する AI（**Google Gemini** または **ChatGPT (OpenAI)**）を選び、それぞれの API キーを入力して保存します。
   - Gemini API キー: [Google AI Studio](https://aistudio.google.com/apikey)
   - OpenAI (ChatGPT) API キー: [OpenAI Platform](https://platform.openai.com/api-keys)
3. API キー未設定の状態でも、画面操作を試せる **デモモード** で全機能をお試しいただけます。

> **プライバシー配慮**: AI に送信するのは音声・写真・症状メモ等の施術情報のみです。患者さんの氏名・フリガナ・電話番号などの個人識別情報は送信しません。

---

## データの保存場所とバックアップ移行（Windows ⇔ Mac）

- データベース: `data/seitai.db`
- 音声・写真ファイル: `data/media/`
- アプリ内の **「設定・バックアップ」** から、データベースと音声・写真をまとめた ZIP ファイルを作成・復元できます。
- Windows で作成したバックアップ ZIP は、そのまま Mac 版の「復元」から読み込むことができます（逆も同様）。
