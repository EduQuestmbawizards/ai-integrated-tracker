from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class OwnerCodeItem(BaseModel):
    code: str = Field(min_length=1, max_length=16)
    label: str = Field(min_length=1, max_length=64)


class StudentProfileCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=255)
    target_country: str = Field(default="USA", max_length=128)
    target_course: str = Field(default="", max_length=255)
    degree_level: str = Field(default="Undergraduate", max_length=64)
    intake: str = Field(default="Fall 2027", max_length=64)
    curriculum: str = Field(default="A-Levels", max_length=128)
    grades_summary: str = Field(default="")
    test_scores: dict = Field(default_factory=dict)
    english_score: dict = Field(default_factory=dict)
    citizenship: str = Field(default="", max_length=128)
    budget_amount: float | None = Field(default=None, ge=0)
    budget_currency: str = Field(default="USD", max_length=16)
    year_one_net_price_target: float | None = Field(default=None, ge=0)
    aid_needed: bool = False
    custom_owner_codes: list[OwnerCodeItem] = Field(default_factory=list)


class StudentProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    target_country: str | None = Field(default=None, max_length=128)
    target_course: str | None = Field(default=None, max_length=255)
    degree_level: str | None = Field(default=None, max_length=64)
    intake: str | None = Field(default=None, max_length=64)
    curriculum: str | None = Field(default=None, max_length=128)
    grades_summary: str | None = None
    test_scores: dict | None = None
    english_score: dict | None = None
    citizenship: str | None = Field(default=None, max_length=128)
    budget_amount: float | None = Field(default=None, ge=0)
    budget_currency: str | None = Field(default=None, max_length=16)
    year_one_net_price_target: float | None = Field(default=None, ge=0)
    aid_needed: bool | None = None
    custom_owner_codes: list[OwnerCodeItem] | None = None


class StudentProfileResponse(BaseModel):
    id: str
    owner_user_id: str
    full_name: str
    target_country: str
    target_course: str
    degree_level: str
    intake: str
    curriculum: str
    grades_summary: str
    test_scores: dict
    english_score: dict
    citizenship: str
    budget_amount: float | None
    budget_currency: str
    year_one_net_price_target: float | None
    aid_needed: bool
    custom_owner_codes: list
    my_role: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class InviteCreateRequest(BaseModel):
    invited_email: EmailStr
    role: Literal["Student", "Parent", "Counselor", "Admin"] = "Parent"
    owner_code: str = Field(default="F", min_length=1, max_length=16)


class InviteCreateResponse(BaseModel):
    id: str
    student_id: str
    invited_email: str
    role: str
    owner_code: str
    status: str
    expires_at: datetime
    invite_token: str


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class MemberResponse(BaseModel):
    id: str
    student_id: str
    user_id: str | None
    invited_email: str
    role: str
    owner_code: str
    status: str
    expires_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}
