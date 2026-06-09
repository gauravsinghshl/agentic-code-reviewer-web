import logging
import os

import httpx

logger = logging.getLogger(__name__)


# Read timeout for a single LLM call. Local models can be slow under load,
# so default high; override via LLM_TIMEOUT (seconds).
_LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "300"))

# Max concurrent HTTP connections kept open to the LLM server. This is just
# the transport pool size; per-request concurrency is bounded by the caller
# (see REVIEW_CONCURRENCY in app.py).
_LLM_POOL = int(os.getenv("LLM_POOL", "16"))


class LocalLLM:

    def __init__(self, model="qwen2.5-coder:7b"):
        self.url = "http://localhost:11434/api/generate"
        self.model = model
        self._client: httpx.AsyncClient | None = None
        logger.debug("LocalLLM initialized (model=%s, url=%s)", self.model, self.url)

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            limits = httpx.Limits(
                max_connections=_LLM_POOL,
                max_keepalive_connections=_LLM_POOL,
            )
            self._client = httpx.AsyncClient(timeout=_LLM_TIMEOUT, limits=limits)
            logger.debug(
                "LocalLLM HTTP client created (timeout=%ss, pool=%d)",
                _LLM_TIMEOUT, _LLM_POOL,
            )
        return self._client

    async def aclose(self):
        if self._client is not None:
            await self._client.aclose()
            self._client = None
            logger.debug("LocalLLM HTTP client closed")

    async def generate(self, prompt: str, format: str | None = None):

        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0},
        }
        if format:
            payload["format"] = format

        logger.info(
            "Calling LLM (model=%s, format=%s, prompt_chars=%d)",
            self.model, format, len(prompt),
        )
        logger.debug("LLM prompt preview: %s", prompt[:500])

        client = self._get_client()
        try:
            response = await client.post(self.url, json=payload)
        except httpx.HTTPError as exc:
            logger.exception("HTTP error while calling LLM at %s: %s", self.url, exc)
            raise

        logger.debug("LLM HTTP status: %s", response.status_code)

        try:
            data = response.json()
        except ValueError:
            logger.exception(
                "LLM response was not valid JSON (status=%s, body=%r)",
                response.status_code, response.text[:500],
            )
            raise

        text = data.get("response", "")
        logger.info("LLM response received (chars=%d)", len(text))
        logger.debug("LLM response preview: %s", text[:500])
        return text