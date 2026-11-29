import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import ReportCategory, ReportStatus, ReportType


class CreateReportRequest(BaseModel):
    type: ReportType
    title: str = Field(..., min_length=1, max_length=100)
    description: str = Field(..., max_length=2000)
    category: ReportCategory
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    event_time: datetime
    reward_amount: Decimal | None = Field(default=None, ge=Decimal("0.0"))

    @model_validator(mode="after")
    def validate_reward(self) -> "CreateReportRequest":
        if self.type == ReportType.FOUND and self.reward_amount is not None:
            raise ValueError("FOUND reports cannot have a reward_amount")
        return self


class UpdateReportRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    category: ReportCategory | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    event_time: datetime | None = None
    reward_amount: Decimal | None = Field(default=None, ge=Decimal("0.0"))
    status: ReportStatus | None = None

    @model_validator(mode="after")
    def validate_location(self) -> "UpdateReportRequest":
        lat_provided = "latitude" in self.model_fields_set
        lon_provided = "longitude" in self.model_fields_set

        if lat_provided and self.latitude is None:
            raise ValueError("latitude cannot be null")
        if lon_provided and self.longitude is None:
            raise ValueError("longitude cannot be null")

        if lat_provided != lon_provided:
            raise ValueError("latitude and longitude must be updated together")

        return self


class ReportImageResponse(BaseModel):
    id: uuid.UUID
    report_id: uuid.UUID
    object_key: str
    content_type: str
    file_size: int
    created_at: datetime
    image_url: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def populate_image_url(self) -> "ReportImageResponse":
        if self.image_url is None:
            self.image_url = f"/api/v1/reports/{self.report_id}/images/{self.id}"
        return self


class ReportResponse(BaseModel):
    id: uuid.UUID
    created_by_user_id: uuid.UUID
    type: ReportType
    title: str
    description: str
    category: ReportCategory
    latitude: float
    longitude: float
    event_time: datetime
    reward_amount: Decimal | None
    status: ReportStatus
    created_at: datetime
    updated_at: datetime
    distance_km: float | None = None
    is_approximate_location: bool = False
    is_hidden: bool = False
    images: list[ReportImageResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ReportListResponse(BaseModel):
    items: list[ReportResponse]
    page: int
    page_size: int
    total: int
    total_pages: int
