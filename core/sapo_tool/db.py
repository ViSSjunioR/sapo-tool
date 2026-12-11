"""SQLite schema (SQLAlchemy 2.0). See docs/architecture.md, section "Dữ liệu"."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


class UTCDateTime(TypeDecorator):
    """Stores naive UTC in SQLite, always returns aware UTC datetimes."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Datetime must be timezone-aware")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


class DecimalText(TypeDecorator):
    """Exact decimal stored as text (SQLite has no exact decimal type)."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else str(Decimal(value))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class StatementLineRow(Base):
    __tablename__ = "statement_lines"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    sheet_id: Mapped[str] = mapped_column(String(100))
    row: Mapped[int] = mapped_column(Integer)
    time_utc: Mapped[datetime] = mapped_column(UTCDateTime)
    amount: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    status_in_sheet: Mapped[str | None] = mapped_column(String(50))
    kind: Mapped[str | None] = mapped_column(String(10))  # None/"transfer" | "cash" (#28)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Set on every read: lines no longer in the sheet keep an older value.
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SourceOrderRow(Base):
    __tablename__ = "source_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(50))
    created_on_utc: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    status: Mapped[str] = mapped_column(String(30))
    total: Mapped[int] = mapped_column(Integer)
    transfer_amount: Mapped[int] = mapped_column(Integer, index=True)
    return_status: Mapped[str] = mapped_column(String(20), default="unreturned")
    lines_json: Mapped[list] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class FetchState(Base):
    __tablename__ = "fetch_state"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    fetched_until_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)
    sheet_id: Mapped[str | None] = mapped_column(String(100))  # last link used (#19)
    last_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # last sheet read


class QueueOrderRow(Base):
    __tablename__ = "queue_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    statement_key: Mapped[str] = mapped_column(
        ForeignKey("statement_lines.key"), unique=True, index=True
    )
    source_order_id: Mapped[int | None] = mapped_column(Integer, index=True)
    source_order_code: Mapped[str | None] = mapped_column(String(50))
    candidate_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), index=True)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    total: Mapped[int] = mapped_column(Integer, default=0)
    vanlieu_order_id: Mapped[int | None] = mapped_column(Integer)
    vanlieu_order_code: Mapped[str | None] = mapped_column(String(50))
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    error: Mapped[str | None] = mapped_column(Text)
    # Sale's edits for this order only (decisions #22, #25), kept across tool 1 reruns:
    # {"source_order_id": int, "targets": {"<position>": variant id}, "prices": {...},
    #  "manual": [{"target_id", "quantity", "price", "rule"?}] (items typed in, no source
    #  order), "extra": [same] (items added after the source order's, e.g. by auto-fill),
    #  "payment_method_id": int}
    overrides: Mapped[dict | None] = mapped_column(JSON)
    edited_by: Mapped[str | None] = mapped_column(String(100))
    edited_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)  # e.g. why it was skipped
    # tool 2: when the create call was sent (dedupe on retry, #8); column F written?
    attempted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[str | None] = mapped_column(String(100))
    sheet_written: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    lines: Mapped[list[QueueLineRow]] = relationship(
        back_populates="queue_order",
        cascade="all, delete-orphan",
        order_by="QueueLineRow.position",
    )


class QueueLineRow(Base):
    __tablename__ = "queue_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_order_id: Mapped[int] = mapped_column(
        ForeignKey("queue_orders.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    source_variant_id: Mapped[int] = mapped_column(Integer)
    source_name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(50))
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    source_price: Mapped[int] = mapped_column(Integer)
    target_variant_id: Mapped[int | None] = mapped_column(Integer)
    target_name: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int] = mapped_column(Integer)
    line_amount: Mapped[int] = mapped_column(Integer)
    issues: Mapped[list] = mapped_column(JSON, default=list)

    queue_order: Mapped[QueueOrderRow] = relationship(back_populates="lines")


class NameMapping(Base):
    __tablename__ = "name_mappings"

    source_variant_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_variant_id: Mapped[int] = mapped_column(Integer)  # 0 when status = no_match
    # One item, several vanlieu165 products (decisions #32): all of them, first = the
    # main one (target_variant_id). None for a plain 1-1 mapping.
    target_ids: Mapped[list | None] = mapped_column(JSON)
    source_name: Mapped[str | None] = mapped_column(Text)
    target_name: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    # usable: rule (auto rule) | auto (Claude picked) | confirmed (a person)
    # not usable: hold (Claude unsure) | rejected | no_match (nothing at vanlieu165)
    status: Mapped[str] = mapped_column(String(20))
    by: Mapped[str | None] = mapped_column(String(100))
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MappingHistory(Base):
    """Every change to name_mappings, kept forever (who mapped what, to undo mistakes)."""

    __tablename__ = "mapping_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_variant_id: Mapped[int] = mapped_column(Integer, index=True)
    old_target_variant_id: Mapped[int | None] = mapped_column(Integer)
    old_status: Mapped[str | None] = mapped_column(String(20))
    new_target_variant_id: Mapped[int | None] = mapped_column(Integer)  # None = removed
    new_status: Mapped[str | None] = mapped_column(String(20))
    by: Mapped[str | None] = mapped_column(String(100))
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ExcludedProduct(Base):
    """Local copy of the exclusions sheet (decisions #30): vanlieu165 products, told
    apart by name + unit, that never go into a created order. The sheet is the source
    of truth; this table is replaced on every read of it."""

    __tablename__ = "excluded_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sheet_row: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(Text, index=True)  # normalized "name|unit"
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(50))
    sku: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(Text)
    added_by: Mapped[str | None] = mapped_column(String(100))
    added_on: Mapped[str | None] = mapped_column(String(30))  # as written in the sheet


class AppMeta(Base):
    """Small key/value facts, e.g. when the exclusions sheet was last read."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | None] = mapped_column(JSON)


class User(Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(100), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), default="sale")  # sale | admin
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tool: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    summary: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


def make_engine(url_or_path: str | Path) -> Engine:
    url = str(url_or_path)
    if "://" not in url:
        Path(url).parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{url}"
    # timeout: wait for the lock instead of failing when the web API and a background
    # tool run write at the same time.
    engine = create_engine(url, connect_args={"timeout": 30} if url.startswith("sqlite") else {})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        if url.startswith("sqlite:///"):
            # WAL: readers (the UI) are not blocked while a tool run writes.
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    return engine


def _add_missing_columns(engine: Engine) -> None:
    """Tiny forward-only migration: add columns that the models gained since the file
    was created (as nullable; SQLite cannot add NOT NULL without a default)."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    ddl = col.type.compile(dialect=engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(engine, expire_on_commit=False)
