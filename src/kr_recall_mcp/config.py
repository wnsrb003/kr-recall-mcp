"""Runtime configuration.

Secrets and tunables come from environment variables so the same image runs
locally, on MCPize, or anywhere else:

    FOODSAFETY_API_KEY      식품안전나라 OpenAPI 인증키 (I0490 / I2715)
    DATA_GO_KR_API_KEY      공공데이터포털 인증키 (화장품 회수·판매중지, 15106958)
    CONSUMER24_API_KEY      소비자24 OpenAPI serviceKey (리콜정보 0206 / 0401 / 0208)

    KR_RECALL_DATA_MODE     auto | live | demo | fixture   (default: auto)
    KR_RECALL_HTTP_TIMEOUT  seconds, default 20
    KR_RECALL_CACHE_TTL     seconds, default 21600 (6h)
    KR_RECALL_LOOKBACK_DAYS recall window scanned for name searches, default 730
    KR_RECALL_MAX_SCAN_PAGES page cap for the food recall snapshot, default 6
    KR_RECALL_FIXTURE_DIR   fixture directory for fixture mode

Modes
-----
auto     live where a key exists; the food-recall source falls back to the
         public ``sample`` key (5 rows per call) so a fresh deployment still
         answers, with ``data_mode="demo"`` visible in every response.
live     only live sources; a missing key makes that source "unavailable".
demo     force the public sample key for the food-recall source.
fixture  no network at all; deterministic fixtures shipped in the package.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

VALID_MODES = ("auto", "live", "demo", "fixture")
SAMPLE_KEY = "sample"
DEFAULT_FIXTURE_DIR = Path(__file__).parent / "data" / "fixtures"


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:  # pragma: no cover - config guard
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    return max(minimum, value)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:  # pragma: no cover - config guard
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for one server process."""

    foodsafety_api_key: str | None = None
    data_go_kr_api_key: str | None = None
    consumer24_api_key: str | None = None
    data_mode: str = "auto"
    http_timeout: float = 20.0
    cache_ttl_seconds: int = 6 * 60 * 60
    lookback_days: int = 730
    max_scan_pages: int = 6
    fixture_dir: Path = field(default=DEFAULT_FIXTURE_DIR)
    page_size: int = 1000

    # ---- derived -----------------------------------------------------------
    @property
    def foodsafety_live(self) -> bool:
        """True when a real (non-sample) food-safety key is configured."""
        return bool(self.foodsafety_api_key and self.foodsafety_api_key != SAMPLE_KEY)

    @property
    def effective_foodsafety_key(self) -> str | None:
        """Key used for openapi.foodsafetykorea.go.kr calls."""
        if self.data_mode == "fixture":
            return "fixture"  # the fixture transport never hits the network
        if self.data_mode == "demo":
            return SAMPLE_KEY
        if self.data_mode == "auto":
            return self.foodsafety_api_key or SAMPLE_KEY
        return self.foodsafety_api_key

    @property
    def demo_mode(self) -> bool:
        """True when food-recall answers come from the 5-row public sample key."""
        if self.data_mode == "fixture":
            return False
        if self.data_mode == "demo":
            return True
        return not self.foodsafety_live

    def source_status(self) -> dict[str, str]:
        """Human/machine readable availability of every upstream."""
        status: dict[str, str] = {}
        if self.data_mode == "fixture":
            return {
                "food_recall": "fixture",
                "overseas_food_ban": "fixture",
                "cosmetics_datagokr": "fixture",
                "cosmetics_consumer24": "fixture",
            }
        status["food_recall"] = (
            "live" if self.foodsafety_live else ("demo" if self.effective_foodsafety_key else "unavailable")
        )
        status["overseas_food_ban"] = status["food_recall"]
        status["cosmetics_datagokr"] = "live" if self.data_go_kr_api_key else "unavailable"
        status["cosmetics_consumer24"] = "live" if self.consumer24_api_key else "unavailable"
        return status


def load_settings() -> Settings:
    """Read settings from the environment (no caching)."""
    mode = os.getenv("KR_RECALL_DATA_MODE", "auto").strip().lower() or "auto"
    if mode not in VALID_MODES:
        raise ValueError(f"KR_RECALL_DATA_MODE must be one of {', '.join(VALID_MODES)}; got {mode!r}")
    fixture_dir = Path(os.getenv("KR_RECALL_FIXTURE_DIR", str(DEFAULT_FIXTURE_DIR)))

    def clean(name: str) -> str | None:
        raw = os.getenv(name, "").strip()
        return raw or None

    return Settings(
        foodsafety_api_key=clean("FOODSAFETY_API_KEY"),
        data_go_kr_api_key=clean("DATA_GO_KR_API_KEY"),
        consumer24_api_key=clean("CONSUMER24_API_KEY"),
        data_mode=mode,
        http_timeout=_env_float("KR_RECALL_HTTP_TIMEOUT", 20.0),
        cache_ttl_seconds=_env_int("KR_RECALL_CACHE_TTL", 6 * 60 * 60, minimum=0),
        lookback_days=_env_int("KR_RECALL_LOOKBACK_DAYS", 730, minimum=7),
        max_scan_pages=_env_int("KR_RECALL_MAX_SCAN_PAGES", 6, minimum=1),
        fixture_dir=fixture_dir,
        page_size=_env_int("KR_RECALL_PAGE_SIZE", 1000, minimum=1),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings used by the tools."""
    return load_settings()
