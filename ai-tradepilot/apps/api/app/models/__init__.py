from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Record, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("singleton_id = 1", name="ck_users_singleton"),)

    singleton_id: Mapped[int] = mapped_column(Integer, unique=True, server_default=text("1"))
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))


class AuthSession(Record, Base):
    __tablename__ = "auth_sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TradingAccount(Record, Base):
    __tablename__ = "trading_accounts"
    __table_args__ = (
        CheckConstraint("currency = 'INR'", name="ck_accounts_currency"),
        CheckConstraint("mode = 'paper'", name="ck_accounts_mode"),
        CheckConstraint("initial_capital > 0 AND cash_balance >= 0", name="ck_accounts_amounts"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), unique=True)
    currency: Mapped[str] = mapped_column(String(3))
    mode: Mapped[str] = mapped_column(String(12))
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class Instrument(Record, Base):
    __tablename__ = "instruments"
    __table_args__ = (
        Index("ix_instruments_exchange_symbol", "exchange", "symbol", unique=True),
        CheckConstraint("lot_size IS NULL OR lot_size > 0", name="ck_instruments_lot_size"),
        CheckConstraint("tick_size IS NULL OR tick_size > 0", name="ck_instruments_tick_size"),
    )

    exchange: Mapped[str] = mapped_column(String(16))
    symbol: Mapped[str] = mapped_column(String(96))
    lot_size: Mapped[int | None]
    tick_size: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))

    provider_key: Mapped[str | None] = mapped_column(String(96), unique=True)
    underlying_key: Mapped[str | None] = mapped_column(String(96), index=True)
    expiry: Mapped[date | None] = mapped_column(Date)
    strike: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    option_side: Mapped[str | None] = mapped_column(String(2))
    synchronized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MarketObservation(Record, Base):
    __tablename__ = "market_observations"
    __table_args__ = (
        Index("ix_market_observations_lookup", "instrument_id", "kind", "observed_at"),
    )

    instrument_id: Mapped[UUID] = mapped_column(ForeignKey("instruments.id", ondelete="RESTRICT"))
    identity: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(16))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    quality: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSONB)


class Strategy(Record, Base):
    __tablename__ = "strategies"
    __table_args__ = (
        Index("ix_strategies_slug_version", "slug", "version", unique=True),
        CheckConstraint("version > 0", name="ck_strategies_version"),
    )

    slug: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    version: Mapped[int]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class AuditLog(Record, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_action_created_at", "action", "created_at"),)

    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(48))
    request_id: Mapped[UUID | None]


class PaperRisk(Base):
    __tablename__ = "paper_risk"
    __table_args__ = (
        CheckConstraint(
            "spread_bps BETWEEN 1 AND 5000 AND freshness_seconds BETWEEN 1 AND 30",
            name="ck_paper_quote_limits",
        ),
        CheckConstraint(
            "slippage_ticks BETWEEN 1 AND 20 AND brokerage >= 0 "
            "AND statutory_bps >= 0 AND transaction_bps >= 0",
            name="ck_paper_costs",
        ),
    )

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), primary_key=True)
    spread_bps: Mapped[int] = mapped_column(server_default=text("500"))
    freshness_seconds: Mapped[int] = mapped_column(server_default=text("5"))
    slippage_ticks: Mapped[int] = mapped_column(server_default=text("1"))
    brokerage: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default=text("0"))
    statutory_bps: Mapped[int] = mapped_column(server_default=text("5"))
    transaction_bps: Mapped[int] = mapped_column(server_default=text("5"))
    killed: Mapped[bool] = mapped_column(server_default=text("false"))
    kill_reason: Mapped[str | None] = mapped_column(String(300))
    kill_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaperPosition(Record, Base):
    __tablename__ = "paper_positions"
    __table_args__ = (
        Index(
            "uq_paper_single_open",
            "account_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        CheckConstraint(
            "quantity > 0 AND entry_price > 0 AND stop > 0 AND stop < entry_price",
            name="ck_paper_position_amounts",
        ),
    )

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), index=True)
    instrument_id: Mapped[UUID] = mapped_column(ForeignKey("instruments.id"))
    instrument_key: Mapped[str] = mapped_column(String(96))
    symbol: Mapped[str] = mapped_column(String(96))
    tick_size: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    quantity: Mapped[int]
    entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    entry_fee: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    stop: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    target: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    mark: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    exit_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    exit_required: Mapped[str | None] = mapped_column(String(32))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_reason: Mapped[str | None] = mapped_column(String(32))
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    exit_fee: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    net_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    notes: Mapped[str] = mapped_column(String(2000), server_default=text("''"))


class PaperOrder(Record, Base):
    __tablename__ = "paper_orders"
    __table_args__ = (UniqueConstraint("account_id", "idempotency_key", name="uq_paper_order_key"),)

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), index=True)
    position_id: Mapped[UUID | None] = mapped_column(ForeignKey("paper_positions.id"))
    idempotency_key: Mapped[UUID]
    fingerprint: Mapped[str] = mapped_column(String(64))
    instrument_key: Mapped[str] = mapped_column(String(96))
    side: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(12))
    quantity: Mapped[int | None]
    rejection: Mapped[str | None] = mapped_column(String(48))


class PaperFill(Record, Base):
    __tablename__ = "paper_fills"

    order_id: Mapped[UUID] = mapped_column(ForeignKey("paper_orders.id"), unique=True)
    quantity: Mapped[int]
    price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    charges: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    quote_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaperLedger(Record, Base):
    __tablename__ = "paper_ledger"
    __table_args__ = (
        UniqueConstraint("account_id", "reference", name="uq_paper_ledger_reference"),
    )

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), index=True)
    fill_id: Mapped[UUID | None] = mapped_column(ForeignKey("paper_fills.id"), unique=True)
    reference: Mapped[str] = mapped_column(String(48))
    kind: Mapped[str] = mapped_column(String(16))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cash_after: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class PaperDay(Base):
    __tablename__ = "paper_days"

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    opening_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    closing_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    minimum_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    peak_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    drawdown: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal(0))
    entries: Mapped[int] = mapped_column(default=0)
    breached: Mapped[bool] = mapped_column(default=False)


class PaperEvent(Record, Base):
    __tablename__ = "paper_events"

    account_id: Mapped[UUID] = mapped_column(ForeignKey("trading_accounts.id"), index=True)
    position_id: Mapped[UUID | None] = mapped_column(ForeignKey("paper_positions.id"))
    category: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(48))
    detail: Mapped[str] = mapped_column(String(300))


class ResearchSession(Base):
    __tablename__ = "research_sessions"

    day: Mapped[date] = mapped_column(primary_key=True)
    windows: Mapped[list] = mapped_column(JSONB)


class HistoricalBar(Base):
    __tablename__ = "historical_bars"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    interval: Mapped[str] = mapped_column(String(4), primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    high: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    low: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    close: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    volume: Mapped[int | None] = mapped_column(BigInteger)


class HistoryCoverage(Base):
    __tablename__ = "history_coverage"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    interval: Mapped[str] = mapped_column(String(4), primary_key=True)
    day: Mapped[date] = mapped_column(ForeignKey("research_sessions.day"), primary_key=True)
    expected: Mapped[int]
    stored: Mapped[int]
    missing: Mapped[int]
    duplicates: Mapped[int]
    invalid: Mapped[int]
    conflicts: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))


class ResearchStrategyConfig(Record, Base):
    __tablename__ = "research_strategy_configs"
    __table_args__ = (UniqueConstraint("user_id", "strategy_id", name="uq_research_user_strategy"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    strategy_id: Mapped[UUID] = mapped_column(ForeignKey("strategies.id"))
    parameters: Mapped[dict] = mapped_column(JSONB)


class ResearchJob(Record, Base):
    __tablename__ = "research_jobs"
    __table_args__ = (Index("ix_research_jobs_status_created", "status", "created_at"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    strategy_id: Mapped[UUID | None] = mapped_column(ForeignKey("strategies.id"))
    kind: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12))
    config: Mapped[dict] = mapped_column(JSONB)
    progress: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(300))
    cancel_requested: Mapped[bool]


class ResearchResult(Base):
    __tablename__ = "research_results"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    payload: Mapped[dict] = mapped_column(JSONB)


class ResearchTrade(Base):
    __tablename__ = "research_trades"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    sequence: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB)


class ResearchEquity(Base):
    __tablename__ = "research_equity"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(primary_key=True)
    equity: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    drawdown: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class MLDataset(Record, Base):
    __tablename__ = "ml_datasets"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), unique=True
    )
    config: Mapped[dict] = mapped_column(JSONB)
    coverage: Mapped[dict] = mapped_column(JSONB)
    fingerprint: Mapped[str] = mapped_column(String(64))
    feature_schema: Mapped[int]


class MLModel(Record, Base):
    __tablename__ = "ml_models"
    __table_args__ = (
        UniqueConstraint("job_id", "algorithm", name="uq_ml_run_algorithm"),
        Index(
            "uq_ml_approved_scope",
            "user_id",
            "symbol",
            "interval",
            "horizon",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("ml_datasets.id", ondelete="CASCADE"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("research_jobs.id", ondelete="CASCADE"))
    algorithm: Mapped[str] = mapped_column(String(16))
    symbol: Mapped[str] = mapped_column(String(16))
    interval: Mapped[str] = mapped_column(String(4))
    horizon: Mapped[int]
    feature_schema: Mapped[int]
    status: Mapped[str] = mapped_column(String(12))
    config: Mapped[dict] = mapped_column(JSONB)
    library_versions: Mapped[dict] = mapped_column(JSONB)
    checksum: Mapped[str] = mapped_column(String(64))
    artifact: Mapped[str] = mapped_column(Text, deferred=True)


class MLEvaluation(Base):
    __tablename__ = "ml_evaluations"

    model_id: Mapped[UUID] = mapped_column(
        ForeignKey("ml_models.id", ondelete="CASCADE"), primary_key=True
    )
    payload: Mapped[dict] = mapped_column(JSONB)


class MLApproval(Record, Base):
    __tablename__ = "ml_approval_audit"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    model_id: Mapped[UUID] = mapped_column(ForeignKey("ml_models.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(300))


class MLPrediction(Record, Base):
    __tablename__ = "ml_predictions"
    __table_args__ = (
        UniqueConstraint("model_id", "candle_at", "threshold_bps", name="uq_ml_prediction_candle"),
    )

    model_id: Mapped[UUID] = mapped_column(ForeignKey("ml_models.id", ondelete="CASCADE"))
    candle_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    threshold_bps: Mapped[int]
    payload: Mapped[dict] = mapped_column(JSONB)


class MLJobLog(Record, Base):
    __tablename__ = "ml_job_logs"

    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), index=True
    )
    message: Mapped[str] = mapped_column(String(200))


class AIConversation(Record, Base):
    __tablename__ = "ai_conversations"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AIContext(Record, Base):
    __tablename__ = "ai_context_snapshots"

    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    payload: Mapped[dict] = mapped_column(JSONB)


class AIMessage(Record, Base):
    __tablename__ = "ai_messages"

    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True
    )
    context_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_context_snapshots.id", ondelete="SET NULL")
    )
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB)


class AIReport(Record, Base):
    __tablename__ = "ai_reports"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    context_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_context_snapshots.id", ondelete="CASCADE"), unique=True
    )
    payload: Mapped[dict] = mapped_column(JSONB)


class AIGeneration(Record, Base):
    __tablename__ = "ai_generation_audit"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="SET NULL"), index=True
    )
    context_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_context_snapshots.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(80))
    cancel_requested: Mapped[bool]
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str | None] = mapped_column(String(48))
    timing: Mapped[dict] = mapped_column(JSONB)


class AgentState(Base):
    __tablename__ = "agent_state"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    config: Mapped[dict] = mapped_column(JSONB)
    runtime: Mapped[dict] = mapped_column(JSONB)
    mode: Mapped[str] = mapped_column(String(12))
    heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRecord(Record, Base):
    __tablename__ = "agent_records"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "key"),
        Index("ix_agent_records_history", "user_id", "kind", "created_at", "id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    key: Mapped[str] = mapped_column(String(180))
    payload: Mapped[dict] = mapped_column(JSONB)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class TelegramState(Base):
    __tablename__ = "telegram_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    destination: Mapped[str] = mapped_column(String(64))
    next_offset: Mapped[int | None] = mapped_column(BigInteger)
    last_update: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    poll_ok: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    poll_error: Mapped[str | None] = mapped_column(String(32))
    last_command: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    send_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_health: Mapped[str | None] = mapped_column(String(32))
    health_reported: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramDelivery(Record, Base):
    __tablename__ = "telegram_deliveries"
    __table_args__ = (
        UniqueConstraint("user_id", "event_key"),
        Index("ix_telegram_delivery_due", "status", "available_at"),
        Index("ix_telegram_delivery_history", "user_id", "created_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    event_key: Mapped[str] = mapped_column(String(240))
    kind: Mapped[str] = mapped_column(String(24))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12))
    attempts: Mapped[int] = mapped_column(Integer)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(32))


class CloudLoginWindow(Base):
    __tablename__ = "cloud_login_window"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int]
    addresses: Mapped[dict] = mapped_column(JSONB)


class CloudEvidence(Base):
    __tablename__ = "cloud_evidence"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    content: Mapped[dict] = mapped_column(JSONB)
