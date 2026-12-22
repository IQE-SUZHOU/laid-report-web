from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint(
            "jenkins",
            "pipeline",
            "report_type",
            "build_id",
            "branch",
            name="uq_reports_identity",
        ),
        Index("ix_reports_updated_at", "updated_at"),
        Index("ix_reports_conclusion", "conclusion"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_type: Mapped[str] = mapped_column(String(100), nullable=False)
    build_id: Mapped[str] = mapped_column(String(256), nullable=False)
    branch: Mapped[str] = mapped_column(String(512), nullable=False)
    jenkins: Mapped[str] = mapped_column(
        String(200), nullable=False, default=""
    )
    pipeline: Mapped[str] = mapped_column(
        String(200), nullable=False, default=""
    )
    report_date: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    latest_version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conclusion: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    total_executed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    versions: Mapped[list[ReportVersion]] = relationship(
        back_populates="report",
        passive_deletes=True,
    )


class ReportVersion(Base):
    __tablename__ = "report_versions"
    __table_args__ = (
        UniqueConstraint("report_id", "version_no", name="uq_report_versions_number"),
        CheckConstraint("source IN ('api', 'edit', 'restore')", name="ck_report_versions_source"),
        Index("ix_report_versions_report_number", "report_id", "version_no"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)

    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    data_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    html: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    html_codec: Mapped[str] = mapped_column(String(16), nullable=False, default="zlib")
    html_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    source: Mapped[str] = mapped_column(String(16), nullable=False)
    template_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    base_version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    report_date: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    conclusion: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    total_executed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    report: Mapped[Report] = relationship(back_populates="versions")


class EmailSmtpSettings(Base):
    __tablename__ = "email_smtp_settings"
    __table_args__ = (
        CheckConstraint(
            "security IN ('starttls', 'ssl', 'none')",
            name="ck_email_smtp_settings_security",
        ),
        CheckConstraint(
            "port >= 1 AND port <= 65535",
            name="ck_email_smtp_settings_port",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direct_mx: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=587)
    security: Mapped[str] = mapped_column(String(16), nullable=False, default="starttls")
    username: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    password: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class EmailSender(Base):
    __tablename__ = "email_senders"
    __table_args__ = (
        UniqueConstraint("email", name="uq_email_senders_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(512), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class EmailRecipient(Base):
    __tablename__ = "email_recipients"
    __table_args__ = (
        UniqueConstraint("email", name="uq_email_recipients_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(512), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class EmailDelivery(Base):
    __tablename__ = "email_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "version_id", "recipient", "attempt_no", name="uq_delivery_attempt"
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'failed')", name="ck_delivery_status"
        ),
        Index("ix_email_deliveries_report", "report_ref", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_ref: Mapped[int] = mapped_column(Integer, nullable=False)
    version_id: Mapped[int | None] = mapped_column(
        ForeignKey("report_versions.id", ondelete="SET NULL"), nullable=True
    )

    report_type: Mapped[str] = mapped_column(String(100), nullable=False)
    build_id: Mapped[str] = mapped_column(String(256), nullable=False)
    branch: Mapped[str] = mapped_column(String(512), nullable=False)
    jenkins: Mapped[str] = mapped_column(
        String(200), nullable=False, default="", server_default=""
    )
    pipeline: Mapped[str] = mapped_column(
        String(200), nullable=False, default="", server_default=""
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    report_date: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    html_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    sender_email: Mapped[str] = mapped_column(
        String(512), nullable=False, default="", server_default=""
    )
    recipient: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(512), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
