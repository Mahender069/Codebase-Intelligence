from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GraphSymbolRecord(Base):
    __tablename__ = "graph_symbols"
    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "file_path",
            "qualified_name",
            "kind",
            "start_line",
            name="uq_graph_symbols_repository_file_name_line",
        ),
        Index("idx_graph_symbols_repository_name", "repository_id", "name"),
        Index("idx_graph_symbols_repository_qualified", "repository_id", "qualified_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    qualified_name: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    extractor_version: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'graph-v1'")
    )
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GraphEdgeRecord(Base):
    __tablename__ = "graph_edges"
    __table_args__ = (
        CheckConstraint("edge_type IN ('call', 'import')", name="ck_graph_edges_type"),
        UniqueConstraint(
            "repository_id",
            "file_path",
            "source_symbol",
            "target_symbol",
            "edge_type",
            "line_number",
            name="uq_graph_edges_repository_file_relation_line",
        ),
        Index("idx_graph_edges_repository_target", "repository_id", "target_symbol", "edge_type"),
        Index("idx_graph_edges_repository_source", "repository_id", "source_symbol", "edge_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    source_symbol: Mapped[str] = mapped_column(String(512), nullable=False)
    target_symbol: Mapped[str] = mapped_column(String(512), nullable=False)
    edge_type: Mapped[str] = mapped_column(String(16), nullable=False)
    extractor_version: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'graph-v1'")
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
