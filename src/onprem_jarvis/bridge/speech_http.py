"""Traced HTTP to the speech service, with this bridge's identity on every request.

When the service is on another machine it is fronted by `tailscale serve` and
requires a shared bearer token, which every request carries along with this
machine's name, so the speech logs can attribute a GPU queue wait
(`docs/plans/completed/plan-remote-speech.md`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Final

import httpx

from onprem_jarvis.core.correlation import outgoing_request
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

#: Read by `onprem_jarvis.speech.auth`, which is not importable here.
CLIENT_HEADER: Final = "X-Jarvis-Client"


class SpeechHttp:
    """POSTs to the speech service, traced until each response is done with.

    Per-request trace headers are added to a copy, never to headers shared by
    other tasks.

    Args:
        http: Shared async HTTP client; the caller owns its lifecycle.
        client_name: This machine's short name, for the service's logs.
        api_token: Shared bearer token, when the service requires one. Blank
            sends no `Authorization` header, for a loopback service.
    """

    def __init__(self, http: httpx.AsyncClient, *, client_name: str, api_token: str = "") -> None:
        self._http = http
        self._headers = {CLIENT_HEADER: client_name}
        if api_token:
            self._headers["Authorization"] = f"Bearer {api_token}"

    @asynccontextmanager
    @traced
    async def request(
        self, operation: str, url: str, **kwargs: Any
    ) -> AsyncIterator[httpx.Response]:
        """Trace a POST until its response is consumed, closed, failed or cancelled."""
        with outgoing_request(f"bridge.speech.{operation}") as headers:
            logger.info("bridge.speech.request.started", extra=log_fields(operation=operation))
            outcome = "ok"
            try:
                async with self._http.stream(
                    "POST", url, headers={**self._headers, **headers}, **kwargs
                ) as response:
                    yield response
            except BaseException as error:
                outcome = type(error).__name__
                raise
            finally:
                logger.info(
                    "bridge.speech.request.finished",
                    extra=log_fields(operation=operation, outcome=outcome),
                )

    async def post(self, operation: str, url: str, **kwargs: Any) -> httpx.Response:
        """POST and read the whole response body.

        Raises:
            httpx.HTTPError: The service could not be reached or the transfer failed.
        """
        async with self.request(operation, url, **kwargs) as response:
            await response.aread()
        return response
