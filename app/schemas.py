from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class PatientCreate(BaseModel):
    patient_code: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=100)
    kana: str = ""
    birth_date: str = ""
    gender: str = ""
    phone: str = ""
    first_visit_date: str = ""
    chief_complaint: str = ""
    medical_history: str = ""
    precautions: str = ""


class PatientUpdate(BaseModel):
    patient_code: Optional[str] = None
    name: Optional[str] = None
    kana: Optional[str] = None
    birth_date: Optional[str] = None
    gender: Optional[str] = None
    phone: Optional[str] = None
    first_visit_date: Optional[str] = None
    chief_complaint: Optional[str] = None
    medical_history: Optional[str] = None
    precautions: Optional[str] = None


class VisitCreate(BaseModel):
    visit_date: Optional[str] = None
    raw_memo: str = ""


class SelfCareItem(BaseModel):
    title: str = Field(..., description="セルフケア・ストレッチの名称")
    steps: str = Field(..., description="具体的なやり方（わかりやすく簡潔に）")
    frequency: str = Field(..., description="目安の回数・時間（例：1日2回 各20秒）")


class AdviceSheetData(BaseModel):
    title: str = Field(default="本日のお身体チェック＆セルフケアアドバイス")
    current_state_summary: str = Field(default="", description="現在のお身体の状態のわかりやすいまとめ")
    treatment_summary: str = Field(default="", description="今回の施術内容と変化のポイント")
    self_care_items: list[SelfCareItem] = Field(default_factory=list, description="自宅でできるセルフケア2〜3個")
    daily_precautions: list[str] = Field(default_factory=list, description="日常生活で気をつけたいポイント2〜3個")
    next_visit_guideline: str = Field(default="", description="次回来院の目安")
    closing_message: str = Field(default="", description="整体師からの温かい一言")


class VisitUpdate(BaseModel):
    visit_date: Optional[str] = None
    status: Optional[str] = None
    raw_memo: Optional[str] = None
    transcript: Optional[str] = None
    symptoms: Optional[str] = None
    posture_findings: Optional[str] = None
    before_condition: Optional[str] = None
    treatment: Optional[str] = None
    after_condition: Optional[str] = None
    therapist_notes: Optional[str] = None
    advice: Optional[AdviceSheetData] = None


class AIAnalysisResult(BaseModel):
    transcript: str = Field(default="", description="音声データからの正確な文字起こし（音声がない場合は空文字またはメモ要約）")
    symptoms: str = Field(default="", description="今回の症状・主訴の整理")
    posture_findings: str = Field(default="", description="写真・視診から読み取れる姿勢や体のバランスの特徴")
    before_condition: str = Field(default="", description="施術前の体の状態・可動域・筋緊張など")
    treatment: str = Field(default="", description="実施した、または予定している施術内容")
    after_condition: str = Field(default="", description="施術後の変化・改善点")
    therapist_notes: str = Field(default="", description="今後の注意点・申し送り・次回に向けたメモ")


class ComplaintCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    is_initial: bool = False
    started_date: Optional[str] = None
    status: str = "active"
    resolved_date: str = ""
    note: str = ""


class ComplaintUpdate(BaseModel):
    title: Optional[str] = None
    is_initial: Optional[bool] = None
    started_date: Optional[str] = None
    status: Optional[str] = None
    resolved_date: Optional[str] = None
    note: Optional[str] = None


class AppointmentCreate(BaseModel):
    patient_id: Optional[int] = None
    patient_name: str = Field(..., min_length=1, max_length=100)
    visit_date: str = Field(..., description="YYYY-MM-DD")
    start_time: str = Field(..., description="HH:MM")
    end_time: Optional[str] = None
    duration_minutes: int = Field(default=60, ge=15, le=300)
    menu: str = "整体コース（60分）"
    memo: str = ""
    status: str = "scheduled"


class AppointmentUpdate(BaseModel):
    patient_id: Optional[int] = None
    patient_name: Optional[str] = None
    visit_date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration_minutes: Optional[int] = None
    menu: Optional[str] = None
    memo: Optional[str] = None
    status: Optional[str] = None


class SettingsUpdate(BaseModel):
    clinic_name: Optional[str] = None
    therapist_name: Optional[str] = None
    clinic_contact: Optional[str] = None
    ai_provider: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    openai_api_key: Optional[str] = None
    openai_model: Optional[str] = None
    gcal_calendar_id: Optional[str] = None
    gcal_default_duration_min: Optional[str] = None
    gcal_embed_url: Optional[str] = None
    gcal_auto_open_on_create: Optional[str] = None
