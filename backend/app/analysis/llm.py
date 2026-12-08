import json
import os
from dataclasses import dataclass
from typing import Literal, TypeVar
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import httpx
from dotenv import dotenv_values
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, OpenAI
from pydantic import BaseModel, Field, ValidationError

from ..settings import ROOT

Response = TypeVar("Response", bound=BaseModel)
DEFAULT_MODEL = "gpt-5.6-luna"
CHAT_PATH = "/chat/completions"


class ProviderError(Exception):
    """A safe error message that excludes provider bodies and credentials."""


class LLMSettings(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    base_url: str = ""
    chat_url: str = ""
    json_mode: bool = True
    model: str = DEFAULT_MODEL
    timeout: float = Field(default=30, gt=0, le=300)
    max_retries: int = Field(default=2, ge=0, le=8)
    batch_size: int = Field(default=10, ge=1, le=100)

    @property
    def model_name(self) -> str:
        return self.model if self.mode == "live" else "reviewlens-keyword-mock"

    @property
    def endpoint(self) -> str:
        return self.chat_url or (self.base_url.rstrip("/") + CHAT_PATH if self.base_url else "")

    def configuration_error(self, api_key: str) -> str | None:
        if self.mode == "mock":
            return None
        try:
            url = urlsplit(self.endpoint)
            valid_url = (
                url.scheme == "https" and url.hostname and url.path.endswith(CHAT_PATH)
                and not (url.username or url.password or url.fragment)
                and (not url.query or bool(self.chat_url))
            )
        except ValueError:
            valid_url = False
        if not valid_url or not api_key.strip() or not self.model.strip():
            return "Live analysis requires LLM_API_KEY, LLM_MODEL, and a valid HTTPS LLM_BASE_URL or LLM_CHAT_URL."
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
    transport: httpx.BaseTransport | None = None

    def complete(self, messages: list[dict], *, json_mode: bool = False) -> str:
        if self.settings.mode != "live":
            raise ProviderError("The HKUST client requires live mode.")
        if error := self.settings.configuration_error(self.api_key):
            raise ProviderError(error)
        location = urlsplit(self.settings.endpoint)
        base_url = urlunsplit(location._replace(path=location.path.removesuffix(CHAT_PATH), query=""))
        http_client = httpx.Client(transport=self.transport, timeout=self.settings.timeout) if self.transport else None
        options = {"response_format": {"type": "json_object"}} if json_mode else {}
        try:
            with OpenAI(
                api_key=self.api_key,
                base_url=base_url,
                default_headers={"api-key": self.api_key},
                default_query=dict(parse_qsl(location.query)),
                timeout=self.settings.timeout,
                max_retries=self.settings.max_retries,
                http_client=http_client,
            ) as client:
                result = client.chat.completions.create(
                    model=self.settings.model, messages=messages, **options,
                )
        except APITimeoutError:
            raise ProviderError("LLM request timed out.") from None
        except APIConnectionError:
            raise ProviderError("Could not connect to the HKUST GenAI provider.") from None
        except APIStatusError as error:
            raise ProviderError(f"LLM provider returned HTTP {error.status_code}.") from None
        except (APIError, ValueError):
            raise ProviderError("LLM returned an invalid or unexpected response.") from None

        if not result.choices or not isinstance(result.choices[0].message.content, str):
            raise ProviderError("LLM returned no text content.")
        return result.choices[0].message.content

    def generate_structured(self, task: str, payload: object, response_schema: type[Response]) -> Response:
        content = self.complete(
            [
                {"role": "system", "content": task + "\nReturn JSON matching this schema: "
                 + json.dumps(response_schema.model_json_schema())},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            json_mode=self.settings.json_mode,
        )
        try:
            return response_schema.model_validate_json(content)
        except ValidationError:
            raise ProviderError("LLM returned invalid or unexpected JSON.") from None
