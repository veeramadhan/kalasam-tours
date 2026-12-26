import logging
from dataclasses import dataclass

import httpx


@dataclass
class TelegramError(Exception):
    code: str
    retry_after: int = 0
    permanent: bool = False


def without_telegram_url(record):
    return "api.telegram.org/bot" not in record.getMessage()


class TelegramClient:
    def __init__(self, token: str, chat_id: int, transport=None):
        self._url = f"https://api.telegram.org/bot{token}"
        self._chat_id = chat_id
        # HTTPX request logs contain the Bot API token in the URL.
        logging.getLogger("httpx").addFilter(without_telegram_url)
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(8, read=30),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self._http.aclose()

    async def call(self, method, payload):
        try:
            response = await self._http.post(f"{self._url}/{method}", json=payload)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise TelegramError("connect_failed") from None
        except httpx.HTTPError:
            raise TelegramError("network_error") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        status = body.get("error_code", response.status_code)
        if response.status_code == 429 or status == 429:
            params = body.get("parameters")
            delay = params.get("retry_after") if isinstance(params, dict) else None
            raise TelegramError(
                "rate_limited", min(delay, 2**31 - 1) if type(delay) is int and delay > 0 else 30
            )
        if response.is_success and body.get("ok") is True and "result" in body:
            return body["result"]
        if status in (400, 401, 403, 404, 409):
            code = {
                400: "request_rejected",
                401: "authentication_failed",
                403: "chat_unavailable",
                404: "authentication_failed",
                409: "poll_conflict",
            }[status]
            raise TelegramError(code, permanent=True)
        raise TelegramError("upstream_unavailable")

    async def updates(self, offset):
        payload = {"timeout": 20, "limit": 100, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        result = await self.call("getUpdates", payload)
        if not isinstance(result, list):
            raise TelegramError("invalid_response")
        return result

    async def send(self, message):
        await self.call("sendMessage", {"chat_id": self._chat_id, "text": message})
