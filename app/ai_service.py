from __future__ import annotations

import base64
import json
import mimetypes
from datetime import date
from pathlib import Path
from typing import Any

from .schemas import AIAnalysisResult, AdviceSheetData, SelfCareItem

TAG_LABELS = {
    "before": "施術前の写真",
    "after": "施術後の写真",
    "posture_front": "姿勢写真（正面）",
    "posture_side": "姿勢写真（側面）",
    "posture_back": "姿勢写真（背面）",
    "other": "その他の写真",
    "voice": "音声メモ・会話録音",
}

ANALYZE_SYSTEM_PROMPT = (
    "あなたは経験豊富な整体院のカルテ記録アシスタントです。\n"
    "提供された【音声録音／文字起こし】【写真（姿勢や患部）】【整体師のメモ】【患者の匿名基礎情報】をもとに、"
    "整体師がカルテとして確認・手直ししやすいように現状を日本語でわかりやすく整理してください。\n\n"
    "【重要なルール】\n"
    "1. 音声がある場合は、会話や施術後メモの内容を漏れなく自然な日本語で `transcript` に文字起こししてください。\n"
    "2. 写真がある場合は、姿勢の傾き・肩や骨盤の左右差・頭部位置・施術前後の変化などを整体の視診所見として "
    "`posture_findings` に具体的に記述してください（医師法に抵触する医学的診断名や病名の断定は絶対に避けてください）。\n"
    "3. 音声やメモに含まれていない事実を勝手に創作せず、読み取れない項目は空欄または『記録なし』としてください。\n"
    "4. 血圧に関する言及は不要です。\n"
    "5. 整体師があとから画面上で手直ししやすいよう、簡潔で読みやすい箇条書き・短文を心がけてください。"
)

ADVICE_SYSTEM_PROMPT = (
    "あなたは丁寧で信頼感のある整体師のアシスタントです。\n"
    "整体師が確認・手直しを終えた【確定カルテ内容】をもとに、患者さんご本人にお渡しする"
    "「A4一枚のわかりやすいアドバイス表」の文章を日本語で作成してください。\n\n"
    "【作成ルール】\n"
    "1. 専門用語はそのまま使わず、一般の患者さんに優しく伝わる表現にかみ砕いてください。\n"
    "2. 医師法・あはき法に抵触する表現（『診断』『治療』『治る』『病名の断定』など）は使わず、"
    "『お身体の状態』『バランス調整』『ケア』『楽になるサポート』などの適切な表現を使ってください。\n"
    "3. `self_care_items` は、今回の症状や姿勢の特徴に合った安全で簡単なセルフケアを 2〜3 個提案してください。\n"
    "4. `daily_precautions` は、日常生活で気をつけやすいポイントを 2〜3 個、簡潔な箇条書きで提案してください。\n"
    "5. 患者さんの注意事項・既往歴がある場合は、それに配慮した無理のない内容にしてください。\n"
    "6. A4一枚にすっきり収まるよう、各項目は長くなりすぎず読みやすくまとめてください。"
)


def _calc_age_group(birth_date_str: str) -> str:
    if not birth_date_str:
        return "不明"
    try:
        bd = date.fromisoformat(birth_date_str[:10])
        today = date.today()
        age = today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
        if age < 0:
            return "不明"
        return f"{(age // 10) * 10}代"
    except ValueError:
        return "不明"


def _guess_mime(file_path: Path, saved_mime: str) -> str:
    if saved_mime and "/" in saved_mime:
        return saved_mime.split(";")[0].strip()
    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed or "application/octet-stream"


def _build_anonymous_context_text(patient_context: dict[str, Any], raw_memo: str) -> str:
    age_group = _calc_age_group(patient_context.get("birth_date", ""))
    gender = patient_context.get("gender") or "不明"
    lines = [
        "【患者の匿名情報（個人特定情報は含みません）】",
        f"- 年代: {age_group}",
        f"- 性別: {gender}",
        f"- 登録されている主訴: {patient_context.get('chief_complaint') or '未登録'}",
        f"- 既往歴: {patient_context.get('medical_history') or 'なし'}",
        f"- 注意事項: {patient_context.get('precautions') or 'なし'}",
        "",
        "【整体師の手入力メモ】",
        raw_memo.strip() or "（メモなし）",
    ]
    return "\n".join(lines)


def _build_advice_user_prompt(
    patient_context: dict[str, Any],
    visit_data: dict[str, Any],
    clinic_name: str,
    therapist_name: str,
) -> str:
    return json.dumps(
        {
            "patient_anonymous_profile": {
                "age_group": _calc_age_group(patient_context.get("birth_date", "")),
                "gender": patient_context.get("gender") or "不明",
                "medical_history": patient_context.get("medical_history") or "なし",
                "precautions": patient_context.get("precautions") or "なし",
            },
            "confirmed_record_by_therapist": {
                "symptoms": visit_data.get("symptoms") or "",
                "posture_findings": visit_data.get("posture_findings") or "",
                "before_condition": visit_data.get("before_condition") or "",
                "treatment": visit_data.get("treatment") or "",
                "after_condition": visit_data.get("after_condition") or "",
                "therapist_notes": visit_data.get("therapist_notes") or "",
            },
            "clinic_info": {
                "clinic_name": clinic_name or "整体院",
                "therapist_name": therapist_name or "担当整体師",
            },
        },
        ensure_ascii=False,
        indent=2,
    )


def _demo_analyze(
    patient_context: dict[str, Any],
    raw_memo: str,
    audio_count: int,
    photo_tags: list[str],
    provider_label: str,
) -> tuple[AIAnalysisResult, str]:
    memo_text = raw_memo.strip()
    chief = patient_context.get("chief_complaint") or "肩・腰まわりの張り感"
    photo_desc = (
        f"アップロードされた写真（{len(photo_tags)}枚: {', '.join(TAG_LABELS.get(t, t) for t in photo_tags)}）を確認。"
        "立位でやや肩の前方巻き込みと左右の肩の高さにわずかな差が見られ、骨盤は軽い前傾傾向。"
        if photo_tags
        else "写真の添付はありません。問診・触診ベースでの所見を記録してください。"
    )
    transcript = (
        f"【デモ文字起こし】音声ファイル（{audio_count}件）の内容を整理しました。"
        f"主訴である「{chief}」を中心に、日常動作での違和感や施術前後の変化について確認。"
        + (f" 補足メモ: {memo_text}" if memo_text else "")
        if audio_count > 0
        else (memo_text or "音声ファイルは未登録です。ここに文字起こし結果が表示されます。")
    )

    result = AIAnalysisResult(
        transcript=transcript,
        symptoms=f"{chief}。{memo_text}" if memo_text else f"{chief}。長時間同じ姿勢が続くと張りが強くなりやすい。",
        posture_findings=photo_desc,
        before_condition="施術前は肩甲骨周囲と背部に筋緊張が強く、動き始めにつっぱり感あり。",
        treatment="周囲筋のほぐし・筋膜リリース、肩甲骨および骨盤まわりの可動域調整を実施。",
        after_condition="施術後は張り感が和らぎ、呼吸のしやすさと関節の動かしやすさに改善がみられた。",
        therapist_notes=f"※現在はデモモード（{provider_label} の API キー未設定）で生成しています。設定画面で Gemini または ChatGPT の API キーを登録すると実際の解析が有効になります。",
    )
    return result, f"デモモードで現状整理を作成しました（設定画面で {provider_label} の API キーを登録すると実際の音声・写真解析が有効になります）。"


def _demo_advice(
    visit_data: dict[str, Any],
    clinic_name: str,
    therapist_name: str,
    provider_label: str,
) -> tuple[AdviceSheetData, str]:
    symptoms = visit_data.get("symptoms") or "お身体の張り・こり"
    posture = visit_data.get("posture_findings") or "姿勢バランスに少し負担がかかりやすい状態"
    treatment = visit_data.get("treatment") or "緊張していた筋肉を丁寧にゆるめ、バランスを整える施術"
    after = visit_data.get("after_condition") or "施術後は動きやすさが改善しています"

    sign = therapist_name or clinic_name or "担当整体師"
    advice = AdviceSheetData(
        title="本日のお身体チェック＆セルフケアアドバイス",
        current_state_summary=(
            f"本日は「{symptoms}」を中心に確認いたしました。"
            f"お身体のバランスとしては、{posture}が見られました。"
        ),
        treatment_summary=(
            f"今回は、{treatment}を行いました。"
            f"施術後は「{after}」と良い変化が出ています。"
        ),
        self_care_items=[
            SelfCareItem(
                title="胸ひらき深呼吸ストレッチ",
                steps="背筋を軽く伸ばし、両手を後ろで組んで肩甲骨をゆっくり寄せます。胸を開いた状態で鼻から吸い、口からゆっくり吐き出します。",
                frequency="1日2〜3回 / ゆっくり5呼吸",
            ),
            SelfCareItem(
                title="肩甲骨まわし体操",
                steps="両手の指先を肩に置き、肘で大きな円を描くように後ろ回しをゆっくり行います。痛みが出ない範囲で心地よく動かしましょう。",
                frequency="朝・夕 各10回",
            ),
            SelfCareItem(
                title="骨盤ゆらゆらリセット",
                steps="椅子に浅く腰掛け、骨盤をゆっくり前後に倒したり起こしたりして腰まわりのこわばりをほどきます。",
                frequency="デスクワークの合間に 10回",
            ),
        ],
        daily_precautions=[
            "同じ姿勢が1時間以上続かないよう、こまめに立ち上がったり軽く伸びをする時間を作りましょう。",
            "本日は血流が良くなっているため、水分を多めにとり、ぬるめのお風呂でゆっくり温まるのがおすすめです。",
            "痛みが出るほど強いストレッチは避け、「気持ちいい」と感じる範囲で続けてみてください。",
        ],
        next_visit_guideline=(
            visit_data.get("therapist_notes")
            or "良い状態を定着させるため、次回は1週間〜10日後を目安にご来院いただくのがおすすめです。"
        ),
        closing_message=(
            f"本日もご来院ありがとうございました。無理のない範囲でセルフケアを取り入れてみてください。"
            f"気になる変化があればいつでもご相談ください。（{sign}）"
        ),
    )
    return advice, f"デモモードでアドバイス表を作成しました（設定画面で {provider_label} の API キーを登録すると個別生成に切り替わります）。"


def _analyze_with_gemini(
    *,
    api_key: str,
    model_name: str,
    patient_context: dict[str, Any],
    raw_memo: str,
    audio_items: list[dict[str, Any]],
    photo_items: list[dict[str, Any]],
    data_dir: Path,
) -> AIAnalysisResult:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    contents: list[Any] = [_build_anonymous_context_text(patient_context, raw_memo)]

    for idx, item in enumerate(audio_items, start=1):
        fp = data_dir / Path(item["file_path"])
        if not fp.exists():
            continue
        mime = _guess_mime(fp, item.get("mime_type", ""))
        contents.append(f"\n[音声ファイル {idx}: {item.get('original_name') or fp.name}]")
        contents.append(types.Part.from_bytes(data=fp.read_bytes(), mime_type=mime))

    for idx, item in enumerate(photo_items, start=1):
        fp = data_dir / Path(item["file_path"])
        if not fp.exists():
            continue
        mime = _guess_mime(fp, item.get("mime_type", ""))
        tag_label = TAG_LABELS.get(item.get("tag", "other"), "写真")
        contents.append(f"\n[写真 {idx}: {tag_label} ({item.get('original_name') or fp.name})]")
        contents.append(types.Part.from_bytes(data=fp.read_bytes(), mime_type=mime))

    response = client.models.generate_content(
        model=model_name or "gemini-2.5-flash",
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=ANALYZE_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=AIAnalysisResult,
            temperature=0.2,
        ),
    )
    return AIAnalysisResult.model_validate_json(response.text)


def _analyze_with_openai(
    *,
    api_key: str,
    model_name: str,
    patient_context: dict[str, Any],
    raw_memo: str,
    audio_items: list[dict[str, Any]],
    photo_items: list[dict[str, Any]],
    data_dir: Path,
) -> AIAnalysisResult:
    from openai import OpenAI

    client = OpenAI(api_key=api_key)

    # 1) 音声がある場合は OpenAI Audio Transcriptions で文字起こし
    transcript_parts: list[str] = []
    for idx, item in enumerate(audio_items, start=1):
        fp = data_dir / Path(item["file_path"])
        if not fp.exists():
            continue
        with fp.open("rb") as af:
            tr = client.audio.transcriptions.create(
                model="whisper-1",
                file=af,
                language="ja",
            )
        text = (getattr(tr, "text", "") or "").strip()
        if text:
            transcript_parts.append(f"[音声{idx}] {text}" if len(audio_items) > 1 else text)

    combined_transcript = "\n".join(transcript_parts)

    # 2) テキスト + 写真(Vision) を ChatGPT に渡して構造化出力
    user_content: list[dict[str, Any]] = [
        {"type": "text", "text": _build_anonymous_context_text(patient_context, raw_memo)},
    ]
    if combined_transcript:
        user_content.append(
            {
                "type": "text",
                "text": f"\n【音声からの文字起こし結果】\n{combined_transcript}",
            }
        )

    for idx, item in enumerate(photo_items, start=1):
        fp = data_dir / Path(item["file_path"])
        if not fp.exists():
            continue
        mime = _guess_mime(fp, item.get("mime_type", ""))
        b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
        tag_label = TAG_LABELS.get(item.get("tag", "other"), "写真")
        user_content.append({"type": "text", "text": f"[写真 {idx}: {tag_label}]"})
        user_content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            }
        )

    completion = client.beta.chat.completions.parse(
        model=model_name or "gpt-4o-mini",
        messages=[
            {"role": "system", "content": ANALYZE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        response_format=AIAnalysisResult,
        temperature=0.2,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise RuntimeError("ChatGPT からの応答を解析できませんでした。")
    if combined_transcript and not parsed.transcript.strip():
        parsed.transcript = combined_transcript
    return parsed


def _advice_with_gemini(
    *,
    api_key: str,
    model_name: str,
    user_prompt: str,
) -> AdviceSheetData:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name or "gemini-2.5-flash",
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=ADVICE_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=AdviceSheetData,
            temperature=0.4,
        ),
    )
    return AdviceSheetData.model_validate_json(response.text)


def _advice_with_openai(
    *,
    api_key: str,
    model_name: str,
    user_prompt: str,
) -> AdviceSheetData:
    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    completion = client.beta.chat.completions.parse(
        model=model_name or "gpt-4o-mini",
        messages=[
            {"role": "system", "content": ADVICE_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        response_format=AdviceSheetData,
        temperature=0.4,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise RuntimeError("ChatGPT からのアドバイス応答を解析できませんでした。")
    return parsed


def analyze_visit_media(
    *,
    provider: str,
    gemini_api_key: str,
    gemini_model: str,
    openai_api_key: str,
    openai_model: str,
    patient_context: dict[str, Any],
    raw_memo: str,
    media_items: list[dict[str, Any]],
    data_dir: Path,
) -> tuple[AIAnalysisResult, bool, str]:
    """
    Step 1 -> Step 2:
    音声ファイル・写真ファイル・メモを選択中の AI（Gemini または ChatGPT）へ送り、文字起こしとカルテ現状整理を返す。
    プライバシー保護のため、患者の氏名・フリガナ・電話番号は送信しない。
    """
    audio_items = [m for m in media_items if m["media_type"] == "audio"]
    photo_items = [m for m in media_items if m["media_type"] == "photo"]

    use_openai = (provider or "gemini").lower() == "openai"
    provider_label = "ChatGPT (OpenAI)" if use_openai else "Gemini"
    active_key = (openai_api_key if use_openai else gemini_api_key).strip()

    if not active_key:
        res, msg = _demo_analyze(
            patient_context,
            raw_memo,
            len(audio_items),
            [p.get("tag", "other") for p in photo_items],
            provider_label,
        )
        return res, True, msg

    if use_openai:
        parsed = _analyze_with_openai(
            api_key=active_key,
            model_name=openai_model or "gpt-4o-mini",
            patient_context=patient_context,
            raw_memo=raw_memo,
            audio_items=audio_items,
            photo_items=photo_items,
            data_dir=data_dir,
        )
    else:
        parsed = _analyze_with_gemini(
            api_key=active_key,
            model_name=gemini_model or "gemini-2.5-flash",
            patient_context=patient_context,
            raw_memo=raw_memo,
            audio_items=audio_items,
            photo_items=photo_items,
            data_dir=data_dir,
        )

    return parsed, False, f"{provider_label} が音声・写真・メモを整理しました。内容を確認して必要に応じて手直ししてください。"


def generate_advice_sheet(
    *,
    provider: str,
    gemini_api_key: str,
    gemini_model: str,
    openai_api_key: str,
    openai_model: str,
    patient_context: dict[str, Any],
    visit_data: dict[str, Any],
    clinic_name: str,
    therapist_name: str,
) -> tuple[AdviceSheetData, bool, str]:
    """
    Step 2 -> Step 3:
    整体師が手直しした確定文言をもう一度選択中の AI（Gemini または ChatGPT）に渡し、患者さん向けの「最終アドバイス表」を生成する。
    """
    use_openai = (provider or "gemini").lower() == "openai"
    provider_label = "ChatGPT (OpenAI)" if use_openai else "Gemini"
    active_key = (openai_api_key if use_openai else gemini_api_key).strip()

    if not active_key:
        res, msg = _demo_advice(visit_data, clinic_name, therapist_name, provider_label)
        return res, True, msg

    user_prompt = _build_advice_user_prompt(patient_context, visit_data, clinic_name, therapist_name)
    if use_openai:
        parsed = _advice_with_openai(
            api_key=active_key,
            model_name=openai_model or "gpt-4o-mini",
            user_prompt=user_prompt,
        )
    else:
        parsed = _advice_with_gemini(
            api_key=active_key,
            model_name=gemini_model or "gemini-2.5-flash",
            user_prompt=user_prompt,
        )

    return parsed, False, f"{provider_label} が手直し後の内容から患者さん向けのアドバイス表を作成しました。"
