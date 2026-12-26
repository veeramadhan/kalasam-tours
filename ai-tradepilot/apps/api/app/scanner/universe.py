import csv
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from app.brokers.base import ProviderError

Universe = Literal["nifty50", "nifty100", "nifty200", "nifty500", "nse", "watchlist"]
INDEX_SIZES = {"nifty50": 50, "nifty100": 100, "nifty200": 200, "nifty500": 500}
CONSTITUENT_SOURCES = (
    "https://archives.nseindia.com/content/indices/ind_{}list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_{}list.csv",
)


class ScannerConfiguration(BaseModel):
    universe: Universe = "nifty50"
    watchlist: list[str] = Field(default_factory=list, max_length=500)
    threshold: int = Field(default=65, ge=50, le=100)
    alert_threshold: int = Field(default=80, ge=50, le=100)
    max_spread_bps: int = Field(default=35, ge=1, le=200)
    min_turnover: int = Field(default=1_000_000, ge=1, le=1_000_000_000)

    @field_validator("watchlist")
    @classmethod
    def clean_watchlist(cls, values):
        normalized = list(dict.fromkeys(value.strip().upper() for value in values))
        if any(not re.fullmatch(r"[A-Z0-9&_.-]{1,32}", value) for value in normalized):
            raise ValueError("Enter NSE trading symbols")
        return normalized

    @model_validator(mode="after")
    def require_watchlist(self):
        if self.universe == "watchlist" and not self.watchlist:
            raise ValueError("Add symbols for the custom universe")
        if self.alert_threshold < self.threshold:
            raise ValueError("Alert threshold must meet the ranking threshold")
        return self


def constituents(index):
    if index not in INDEX_SIZES:
        raise ValueError("Unsupported index")
    for source in CONSTITUENT_SOURCES:
        try:
            with httpx.stream("GET", source.format(index), timeout=4) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 256_000:
                        raise ValueError("Constituent file too large")
            rows = csv.DictReader(data.decode("utf-8-sig").splitlines())
            members = {
                row["ISIN Code"].strip(): row["Industry"].strip() or None
                for row in rows if row["Series"].strip() == "EQ"
            }
            if INDEX_SIZES[index] * 0.9 <= len(members) <= INDEX_SIZES[index] * 1.15:
                return members
        except (httpx.HTTPError, KeyError, ValueError, AttributeError):
            continue
    raise ProviderError("constituents_unavailable")


def discover(master, suspended, members=None):
    # Upstox can reuse a key across several NSE series for the same ISIN.
    suspensions = [
        row for row in suspended
        if row.get("segment") == "NSE_EQ" and row.get("instrument_type") in (None, "EQ")
    ]
    blocked = {row.get("instrument_key") for row in suspensions}
    blocked_isins = {row.get("isin") for row in suspensions}
    stocks = {}
    for row in master:
        if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
            continue
        isin, key, symbol = (
            row.get(field) for field in ("isin", "instrument_key", "trading_symbol")
        )
        if (
            not isinstance(isin, str) or not re.fullmatch(r"INE[A-Z0-9]{9}", isin)
            or not symbol or key != f"NSE_EQ|{isin}" or key in blocked
        ):
            continue
        if isin in blocked_isins or row.get("security_type") not in (None, "NORMAL"):
            continue
        if members is not None and isin not in members:
            continue
        stocks[key] = {
            "key": key, "symbol": symbol, "name": row.get("name") or symbol,
            "sector": members.get(isin) if members is not None else None,
        }
    if not stocks:
        raise ProviderError("empty_stock_universe")
    return sorted(stocks.values(), key=lambda stock: stock["symbol"])
