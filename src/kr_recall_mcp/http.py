"""Small HTTP helper shared by every upstream client."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "kr-recall-mcp/0.1 (+https://github.com/wnsrb003/kr-recall-mcp)"


class UpstreamError(RuntimeError):
    """An upstream registry could not be read.

    ``code`` keeps the provider's own error code (INFO-100, 30, ...) so the
    tool layer can translate it into an actionable message instead of leaking
    raw provider text.
    """

    def __init__(self, source: str, message: str, *, code: str | None = None, status: int | None = None):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message
        self.code = code
        self.status = status


class HttpClient:
    """JSON/text GET with a short retry budget for transient failures."""

    def __init__(
        self,
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
        retries: int = 2,
        backoff: float = 0.4,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
            transport=transport,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/xml, */*"},
        )
        self._retries = retries
        self._backoff = backoff

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(
        self,
        source: str,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(self._retries + 1):
            try:
                response = await self._client.get(url, params=params)
            except httpx.TimeoutException as exc:
                last_error = exc
                log.warning("%s timeout (attempt %s) url=%s", source, attempt + 1, url)
            except httpx.HTTPError as exc:
                last_error = exc
                log.warning("%s transport error (attempt %s): %s", source, attempt + 1, exc)
            else:
                if response.status_code >= 500:
                    last_error = UpstreamError(
                        source, f"server error {response.status_code}", status=response.status_code
                    )
                    log.warning("%s HTTP %s (attempt %s)", source, response.status_code, attempt + 1)
                elif response.status_code >= 400:
                    raise UpstreamError(
                        source,
                        f"request rejected with HTTP {response.status_code}",
                        status=response.status_code,
                    )
                else:
                    return response
            if attempt < self._retries:
                await asyncio.sleep(self._backoff * (2**attempt))
        if isinstance(last_error, UpstreamError):
            raise last_error
        raise UpstreamError(source, f"network failure: {last_error}")

    async def get_json(self, source: str, url: str, params: dict[str, Any] | None = None) -> Any:
        response = await self.get(source, url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError(source, "response was not valid JSON", status=response.status_code) from exc

    async def get_text(self, source: str, url: str, params: dict[str, Any] | None = None) -> str:
        response = await self.get(source, url, params)
        # Korean government APIs occasionally answer UTF-8 without a charset header.
        encoding = response.encoding or "utf-8"
        if encoding.lower() in {"iso-8859-1", "ascii"}:
            encoding = "utf-8"
        try:
            return response.content.decode(encoding, errors="replace")
        except LookupError:  # pragma: no cover - exotic charset header
            return response.content.decode("utf-8", errors="replace")
