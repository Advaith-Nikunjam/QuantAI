import os
from pathlib import Path
from decimal import Decimal
from dataclasses import dataclass, field

@dataclass(frozen=True)
class Config:
    db: Path = field(default_factory=lambda: Path(os.getenv("QUANTAI_DB", "data/quantai.sqlite3")))
    source: str = field(default_factory=lambda: os.getenv("QUANTAI_SOURCE", "coindcx"))
    initial_inr: Decimal = field(default_factory=lambda: Decimal(os.getenv("QUANTAI_PAPER_CAPITAL", "1000")))
    api_token: str = field(default_factory=lambda: os.getenv("QUANTAI_TOKEN", ""))
    poll_seconds: int = field(default_factory=lambda: int(os.getenv("QUANTAI_POLL_SECONDS", "75")))
    paper_entries: bool = field(default_factory=lambda: os.getenv("QUANTAI_PAPER_ENTRIES", "false").lower() == "true")
    fx_inr: Decimal = field(default_factory=lambda: Decimal(os.getenv("QUANTAI_RESEARCH_INR_PER_USDT", "0")))
    symbols: tuple = ("B-BTC_USDT", "B-ETH_USDT", "B-SOL_USDT", "B-XRP_USDT", "B-BNB_USDT")
    def __post_init__(self):
        if self.source not in {"coindcx","replay"}: raise ValueError("Explicit source must be coindcx or replay")
        if not self.initial_inr.is_finite() or self.initial_inr <= 0: raise ValueError("Positive capital required")
        if not self.fx_inr.is_finite() or self.fx_inr < 0: raise ValueError("Invalid research FX")
        if self.poll_seconds < 30: raise ValueError("Minimum poll interval is 30 seconds")
        if self.source == "replay" and self.db.name == "quantai.sqlite3": raise ValueError("Replay requires a separate database; set QUANTAI_DB")
