from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.utils import utcnow

STAGES = ["downloading", "transcribing", "analyzing", "rendering"]
ACTIVE_STATUSES = ["queued", *STAGES]
UPLOAD_PREFIX = "upload://"  # source_url of projects created from an uploaded file
PROJECT_STATUSES = [*ACTIVE_STATUSES, "completed", "failed"]


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    source_url: Mapped[str] = mapped_column(String(500))
    video_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    uploader: Mapped[str | None] = mapped_column(String(200), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_video_path: Mapped[str | None] = mapped_column(String(500), nullable=True)  # relative to STORAGE_DIR
    options_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="projects")
    transcript = relationship("Transcript", back_populates="project", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    highlights = relationship("Highlight", back_populates="project", cascade="all, delete-orphan", passive_deletes=True, order_by="Highlight.start_time")
    clips = relationship("Clip", back_populates="project", cascade="all, delete-orphan", passive_deletes=True)
    jobs = relationship("Job", back_populates="project", cascade="all, delete-orphan", passive_deletes=True, order_by="Job.id")

    @property
    def is_upload(self) -> bool:
        return self.source_url.startswith(UPLOAD_PREFIX)

    @property
    def display_title(self) -> str:
        return self.title or self.video_title or self.source_url


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, unique=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    full_text: Mapped[str] = mapped_column(Text, default="")
    segments_json: Mapped[str] = mapped_column(Text, default="[]")  # [{start,end,text,words:[{start,end,word}]}]

    project = relationship("Project", back_populates="transcript")


class Highlight(Base):
    __tablename__ = "highlights"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(16), default="hook")  # funny|opinion|story|debate|hook
    hook_text: Mapped[str] = mapped_column(Text, default="")
    quality: Mapped[float] = mapped_column(Float, default=5.0)

    project = relationship("Project", back_populates="highlights")
