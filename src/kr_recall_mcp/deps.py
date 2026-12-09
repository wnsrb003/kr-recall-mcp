"""Runtime wiring (settings, HTTP client, source adapters)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .cache import TTLCache
from .config import Settings, get_settings
from .fixtures import fixture_transport
from .http import HttpClient
from .sources.cosmetics import CosmeticsSource
from .sources.foodsafety import FoodSafetySource


@dataclass
class Runtime:
    settings: Settings
    http: HttpClient
    foodsafety: FoodSafetySource
    cosmetics: CosmeticsSource

    async def aclose(self) -> None:
        await self.http.aclose()


def build_runtime(
    settings: Settings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Runtime:
    settings = settings or get_settings()
    if transport is None and settings.data_mode == "fixture":
        transport = fixture_transport(settings.fixture_dir)
    http = HttpClient(timeout=settings.http_timeout, transport=transport)
    cache = TTLCache()
    return Runtime(
        settings=settings,
        http=http,
        foodsafety=FoodSafetySource(settings, http, cache),
        cosmetics=CosmeticsSource(settings, http),
    )


_runtime: Runtime | None = None


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = build_runtime()
    return _runtime


def set_runtime(runtime: Runtime | None) -> None:
    """Replace the process runtime (tests, reloads)."""
    global _runtime
    _runtime = runtime


async def reset_runtime() -> None:
    global _runtime
    if _runtime is not None:
        await _runtime.aclose()
    _runtime = None
