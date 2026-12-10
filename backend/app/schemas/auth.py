import re
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)
    phone: str = Field(min_length=7, max_length=32)
    # Admin cannot be chosen at registration
    role: Literal["Student", "Parent", "Counselor"] = "Student"

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        cleaned = re.sub(r"[\s\-()]", "", v.strip())
        if not re.match(r"^\+[1-9]\d{6,14}$", cleaned):
            raise ValueError("Phone must include country code (e.g. +14155552671 or +919876543210)")
        return cleaned


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    phone: str = ""
    approval_status: str = "approved"
    is_active: bool

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    user: UserResponse
    csrf_token: str = ""
    message: str = ""
