from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.brokers.base import Index, Interval

Topic = Literal["market", "technical", "volatility", "options", "research", "models", "risk"]
ModelName = r"^[a-zA-Z0-9_.:/-]{1,80}$"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Scope(Input):
    index: Index = "nifty"
    interval: Interval = "15m"
    expiry: date | None = None
    include_drafts: bool = False


class ConversationRequest(Input):
    title: str = Field(default="Market research", min_length=1, max_length=100)


class ReportRequest(Scope):
    model: str | None = Field(default=None, pattern=ModelName)


class ChatRequest(ReportRequest):
    question: str = Field(min_length=1, max_length=750)


class Fact(BaseModel):
    id: str
    topic: Topic
    text: str
    source: str
    as_of: str | None = None


class Section(Input):
    topic: Topic
    evidence: list[str] = Field(min_length=1, max_length=5)


class Plan(Input):
    sections: list[Section] = Field(min_length=1, max_length=7)
