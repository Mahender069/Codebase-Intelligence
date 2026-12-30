from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class RepositoryRecord(Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_url", name="uq_repositories_tenant_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, default="default"
    )
    source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    current_revision: Mapped[str | None] = mapped_column(String(128))
    graph_version: Mapped[str | None] = mapped_column(String(32))
    history_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    history_accessible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    chunks = relationship(
        "ChunkRecord",
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    jobs = relationship(
        "IngestionJobRecord",
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
