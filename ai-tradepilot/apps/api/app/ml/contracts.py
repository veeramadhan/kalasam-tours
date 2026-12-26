from typing import Literal
from uuid import UUID

from pydantic import Field

from app.brokers.base import Index, Interval
from app.research.contracts import Input, Window

Algorithm = Literal["all", "majority", "logistic", "xgboost", "lightgbm"]
Horizon = Literal[1, 3, 5]


class DatasetRequest(Window):
    horizon: Horizon = 3
    threshold_bps: int = Field(default=10, ge=1, le=200)
    volatility_adjusted: bool = False


class TrainRequest(Input):
    dataset_id: UUID
    algorithm: Algorithm = "all"
    trials: int = Field(default=3, ge=1, le=3)
    seed: int = Field(default=42, ge=0, le=65535)


class ApprovalRequest(Input):
    reason: str = Field(min_length=1, max_length=300, pattern=r"\S")


class InferenceRequest(Input):
    index: Index = "nifty"
    interval: Interval = "15m"
    horizon: Horizon = 3
    threshold_bps: int = Field(default=5000, ge=3400, le=10000)
