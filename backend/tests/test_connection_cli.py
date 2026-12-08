import httpx
import pytest

import test_llm_connection as cli

from backend.app.analysis.llm import DEFAULT_MODEL, LLMSettings, OpenAIClient

@pytest.mark.parametrize(("mode", "code", "message"), [
    ("mock", 1, "Mock mode"),
    ("live", 0, "live connection successful"),
])
def test_connection_script(monkeypatch, capsys, mode, code, message):
    settings = LLMSettings(mode=mode, base_url="https://example.test/hkust-genai/v1", max_retries=0)
    calls = []

    def server(request):
        calls.append(request)
        assert request.headers["api-key"] == "local-test-key"
        assert request.url.path == "/hkust-genai/v1/chat/completions"
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"ok": true}'}}],
        })

    monkeypatch.setattr(cli, "load_settings", lambda: (settings, "local-test-key"))
    monkeypatch.setattr(cli, "OpenAIClient", lambda *args: OpenAIClient(*args, transport=httpx.MockTransport(server)))
    assert cli.main() == code
    streams = capsys.readouterr()
    assert message in streams.out + streams.err
    assert "local-test-key" not in streams.out + streams.err
    assert len(calls) == int(mode == "live")
    assert settings.model == DEFAULT_MODEL == "gpt-5.6-luna"
