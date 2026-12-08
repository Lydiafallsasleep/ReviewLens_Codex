"""Test the configured HKUST chat endpoint with a single synthetic request."""

import json
import sys

from pydantic import ValidationError

from backend.app.analysis.llm import OpenAIClient, ProviderError, load_settings


def main() -> int:
    try:
        settings, api_key = load_settings()
    except ValidationError as error:
        fields = ", ".join(str(issue["loc"][0]).upper() for issue in error.errors())
        print(f"Invalid LLM configuration fields: {fields}", file=sys.stderr)
        return 1
    if settings.mode != "live":
        print("Mock mode is active. Set LLM_MODE=live to test the actual HKUST service.", file=sys.stderr)
        return 1
    try:
        content = OpenAIClient(settings, api_key).complete(
            [{"role": "user", "content": 'Return exactly this JSON object: {"ok": true}'}],
            json_mode=settings.json_mode,
        )
    except ProviderError as error:
        print(f"HKUST GenAI connection failed: {error}", file=sys.stderr)
        return 1
    try:
        valid = json.loads(content) == {"ok": True}
    except ValueError:
        valid = False
    if not valid:
        print("HKUST chat responded, but returned unexpected JSON for the test prompt.", file=sys.stderr)
        return 1
    print(f"HKUST GenAI live connection successful. Configured model: {settings.model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
