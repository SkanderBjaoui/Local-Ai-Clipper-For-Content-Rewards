"""Pydantic request/response models."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Platform = Literal["shorts", "tiktok", "reels"]
SubtitleStyle = Literal["classic", "bold_pop", "minimal"]
Reframe = Literal["blur", "face"]


class _ProjectSettings(BaseModel):
    """Processing options shared by "from YouTube link" and "from uploaded file" projects."""
    title: str = Field(default="", max_length=200)
    platform: Platform = "shorts"
    num_clips: int = Field(default=5, ge=1, le=15)
    min_len: int = Field(default=20, ge=15, le=60)
    max_len: int = Field(default=45, ge=15, le=60)
    subtitle_style: SubtitleStyle = "classic"
    subtitles: bool = True
    music: bool = False
    music_track: str | None = Field(default=None, max_length=255)
    language: str = Field(default="auto", max_length=8)
    reframe: Reframe = "blur"
    delete_source: bool = False

    @field_validator("title", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        v = v.strip().lower()
        if v != "auto" and not (2 <= len(v) <= 8 and v.replace("-", "").isalpha()):
            raise ValueError("Language must be 'auto' or a code such as 'en'.")
        return v

    @model_validator(mode="after")
    def _range(self):
        if self.max_len < self.min_len:
            raise ValueError("Maximum clip length must be >= minimum clip length.")
        return self


class ProjectCreate(_ProjectSettings):
    url: str = Field(min_length=10, max_length=500)

    @field_validator("url", mode="before")
    @classmethod
    def _strip_url(cls, v):
        return v.strip() if isinstance(v, str) else v


class ProjectUpload(_ProjectSettings):
    """Options sent (as JSON in the `options` form field) together with an uploaded video file."""


class ProjectOptions(BaseModel):
    """What the pipeline reads from projects.options_json."""
    platform: str = "shorts"
    num_clips: int = 5
    min_len: int = 20
    max_len: int = 45
    subtitle_style: str = "classic"
    subtitles: bool = True
    music: bool = False
    music_track: str | None = None
    language: str = "auto"
    reframe: str = "blur"
    delete_source: bool = False


class ClipUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    caption: str = Field(default="", max_length=2000)


class AdminUserEdit(BaseModel):
    role: Literal["user", "admin"]
    is_active: bool
    storage_quota_mb: int = Field(ge=100, le=10_000_000)
    new_password: str = ""
