import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1, max_length=512)


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def validate_name_not_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Name cannot be purely whitespace")
        return stripped


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=128)


class UserResponse(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    role: str = "USER"
    is_suspended: bool = False
    is_deleted: bool = False
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AccountDeleteRequest(BaseModel):
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Current password for re-authentication",
    )
    confirmation: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Explicit confirmation phrase ('DELETE' or 'DELETE ACCOUNT')",
    )
    reason: str | None = Field(
        None, max_length=500, description="Optional deletion reason"
    )


class AccountDeleteResponse(BaseModel):
    status: str = "DELETED"
    message: str = "Account successfully deleted and data scrubbed."
    deleted_at: datetime
