import json
import os
import time
from dataclasses import dataclass
from typing import Literal, TypeVar
from urllib.parse import urlsplit

import httpx2
from dotenv import dotenv_values
from pydantic import BaseModel, Field, ValidationError

from ..settings import ROOT

Response = TypeVar("Response", bound=BaseModel)


class ProviderError(Exception):
    """A safe error message that excludes provider bodies and credentials."""


class LLMSettings(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    base_url: str = ""
    chat_url: str = ""
    auth_header: Literal["Authorization", "api-key", "Ocp-Apim-Subscription-Key"] = "Authorization"
    json_mode: bool = True
    model: str = ""
    timeout: float = Field(default=30, gt=0, le=300)
    max_retries: int = Field(default=2, ge=0, le=8)
    batch_size: int = Field(default=10, ge=1, le=100)

    @property
    def model_name(self) -> str:
        return self.model if self.mode == "live" else "reviewlens-keyword-mock"

    @property
    def endpoint(self) -> str:
        return self.chat_url or (self.base_url.rstrip("/") + "/chat/completions" if self.base_url else "")

    def configuration_error(self, api_key: str) -> str | None:
        if self.mode == "mock":
            return None
        try:
            url = urlsplit(self.endpoint)
            valid_url = url.scheme in ("http", "https") and url.hostname and not (
                url.username or url.password or (url.query and not self.chat_url) or url.fragment
            )
        except ValueError:
            valid_url = False
        if not valid_url or not api_key.strip() or not self.model.strip():
            return "Live analysis requires LLM_API_KEY, LLM_BASE_URL or LLM_CHAT_URL (HTTP or HTTPS), and LLM_MODEL."
        return None


def load_settings() -> tuple[LLMSettings, str]:
    file_values = dotenv_values(ROOT / ".env")
    fields = {
        field: value
        for field in LLMSettings.model_fields
        if (value := os.environ.get(f"LLM_{field.upper()}", file_values.get(f"LLM_{field.upper()}"))) is not None
    }
    return LLMSettings(**fields), os.environ.get("LLM_API_KEY", file_values.get("LLM_API_KEY") or "")


@dataclass(repr=False)
class OpenAIClient:
    settings: LLMSettings
    api_key: str
    transport: httpx2.BaseTransport | None = None

    def generate_structured(self, task: str, payload: object, response_schema: type[Response]) -> Response:
        request = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": task + "\nReturn JSON matching this schema: "
                 + json.dumps(response_schema.model_json_schema())},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }
        if self.settings.json_mode:
            request["response_format"] = {"type": "json_object"}
        header = self.settings.auth_header
        token = f"Bearer {self.api_key}" if header == "Authorization" else self.api_key
        with httpx2.Client(timeout=self.settings.timeout, transport=self.transport) as client:
            for attempt in range(self.settings.max_retries + 1):
                try:
                    result = client.post(
                        self.settings.endpoint, json=request, headers={header: token}
                    )
                except httpx2.TimeoutException:
                    error = "LLM request timed out."
                except httpx2.TransportError:
                    error = "Could not connect to the LLM provider."
                else:
                    if result.is_success:
                        try:
                            content = result.json()["choices"][0]["message"]["content"]
                            return response_schema.model_validate_json(content)
                        except (ValueError, TypeError, KeyError, IndexError, ValidationError):
                            raise ProviderError("LLM returned invalid or unexpected JSON.") from None
                    error = f"LLM provider returned HTTP {result.status_code}."
                    if result.status_code not in (408, 429) and result.status_code < 500:
                        raise ProviderError(error)
                if attempt < self.settings.max_retries:
                    time.sleep(min(0.25 * 2**attempt, 4))
        raise ProviderError(error)
