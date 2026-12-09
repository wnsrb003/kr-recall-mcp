"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from kr_recall_mcp.config import Settings
from kr_recall_mcp.deps import Runtime, build_runtime, set_runtime


@pytest.fixture
def fixture_settings() -> Settings:
    return Settings(data_mode="fixture")


@pytest.fixture
async def runtime(fixture_settings: Settings):
    rt: Runtime = build_runtime(fixture_settings)
    set_runtime(rt)
    try:
        yield rt
    finally:
        set_runtime(None)
        await rt.aclose()
