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
    strategy: str = field(default_factory=lambda: os.getenv("QUANTAI_STRATEGY", "baseline"))
    slippage: Decimal = field(default_factory=lambda: Decimal(os.getenv("QUANTAI_RESEARCH_SLIPPAGE", ".0007")))
    funding_rate: Decimal | None = field(default_factory=lambda: Decimal(os.environ["QUANTAI_RESEARCH_FUNDING_8H"]) if os.getenv("QUANTAI_RESEARCH_FUNDING_8H") else None)
    max_paper_leverage: int = field(default_factory=lambda: int(os.getenv("QUANTAI_PAPER_MAX_LEVERAGE", "1")))
    adaptive_allocator: bool = field(default_factory=lambda: os.getenv("QUANTAI_ADAPTIVE_ALLOCATOR", "false").lower()=="true")
    paper_policy_v2: bool = field(default_factory=lambda: os.getenv("QUANTAI_PAPER_POLICY_V2", "false").lower()=="true")
    bulk_scanner: bool = field(default_factory=lambda: os.getenv("QUANTAI_BULK_SCANNER", "false").lower()=="true")
    quote_poll_seconds: int = field(default_factory=lambda: int(os.getenv("QUANTAI_QUOTE_POLL_SECONDS", "10")))
    hot_universe: int = field(default_factory=lambda: int(os.getenv("QUANTAI_HOT_UNIVERSE", "30")))
    scan_limit: int = field(default_factory=lambda: int(os.getenv("QUANTAI_SCAN_LIMIT", "5")))
    require_token: bool = field(default_factory=lambda: os.getenv("QUANTAI_REQUIRE_TOKEN", "false").lower()=="true")
    symbols: tuple = ("B-BTC_USDT", "B-ETH_USDT", "B-SOL_USDT", "B-XRP_USDT", "B-BNB_USDT")
    def __post_init__(self):
        if self.require_token and len(self.api_token)<32:raise ValueError("Production token must contain at least 32 characters")
        if self.source not in {"coindcx","replay"}: raise ValueError("Explicit source must be coindcx or replay")
        if not self.initial_inr.is_finite() or self.initial_inr <= 0: raise ValueError("Positive capital required")
        if not self.fx_inr.is_finite() or self.fx_inr < 0: raise ValueError("Invalid research FX")
        from .strategies import VERSIONS
        if self.strategy not in VERSIONS: raise ValueError("Unsupported research strategy")
        if not self.slippage.is_finite() or not Decimal(0)<=self.slippage<=Decimal(".05"): raise ValueError("Invalid slippage assumption")
        if self.funding_rate is not None and (not self.funding_rate.is_finite() or abs(self.funding_rate)>Decimal(".05")): raise ValueError("Invalid modeled funding")
        if not 1<=self.max_paper_leverage<=5: raise ValueError("Experimental paper leverage must be 1-5")
        if not 1<=self.scan_limit<=12: raise ValueError("Scan limit 1–12 per cycle")
        if self.adaptive_allocator and (not self.paper_policy_v2 or not self.bulk_scanner or self.source!="coindcx"):raise ValueError("Adaptive allocator requires opt-in public bulk paper policy")
        if self.bulk_scanner and self.source!="coindcx":raise ValueError("Bulk scanner requires public CoinDCX source")
        if not 10<=self.quote_poll_seconds<=60:raise ValueError("Quote polling interval must be 10–60 seconds")
        if not 5<=self.hot_universe<=50:raise ValueError("Hot universe must be 5–50 instruments")
        if self.poll_seconds < 30: raise ValueError("Minimum poll interval is 30 seconds")
        if self.source == "replay" and self.db.name == "quantai.sqlite3": raise ValueError("Replay requires a separate database; set QUANTAI_DB")
