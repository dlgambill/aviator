"""Offline tests for the AI providers: every HTTP call is mocked, no key or network needed.

These check what each provider is sent and how its answer (or error) is read. They do not
prove the live APIs accept these requests: that needs a real key for each provider.
"""
import io, json, os, socket, sys, urllib.error
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import aviator as A

SHEET = {"summary": "needs a brim", "settings": [{"key": "brim_width", "label": "Brim width", "value": "8 mm", "set": "8",
                                                  "from": "5 mm", "why": "tall part on a small base"}],
         "structural": {"is": False, "why": None}, "watch": ["tall and thin"], "orientation": None}
REQ = {"system": "SYSTEM PROMPT", "text": "BRIEF TEXT", "image": "iVBORw0KGgo="}


class Resp:
    def __init__(self, body):
        self.body = body if isinstance(body, (bytes, str)) else json.dumps(body)

    def read(self):
        return self.body.encode() if isinstance(self.body, str) else self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(url, code, body):
    raw = (body if isinstance(body, str) else json.dumps(body)).encode()
    return urllib.error.HTTPError(url, code, "err", {}, io.BytesIO(raw))


@pytest.fixture
def net(monkeypatch):
    """Queue answers (dicts, or exceptions to raise); records every request sent."""
    state = {"answers": [], "sent": []}

    def fake_urlopen(req, timeout=None):
        state["sent"].append({"url": req.full_url, "headers": {k.lower(): v for k, v in req.header_items()},
                              "body": json.loads(req.data.decode()), "timeout": timeout})
        a = state["answers"].pop(0)
        if isinstance(a, BaseException):
            raise a
        if callable(a):
            raise a(req.full_url)
        return Resp(a)

    monkeypatch.setattr(A.urllib.request, "urlopen", fake_urlopen)
    return state


def anthropic_ok(text=None, **kw):
    return dict({"model": "claude-sonnet-5-5", "stop_reason": "end_turn",
                 "content": [{"type": "text", "text": text if text is not None else json.dumps(SHEET)}],
                 "usage": {"input_tokens": 1000, "output_tokens": 500}}, **kw)


def gemini_ok(text=None, **kw):
    return dict({"modelVersion": "gemini-3.8-flash",
                 "candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
                     {"text": "thinking...", "thought": True}, {"text": text if text is not None else json.dumps(SHEET)}]}}],
                 "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 300, "thoughtsTokenCount": 200}}, **kw)


def openai_ok(text=None, **kw):
    return dict({"model": "gpt-6.2-sol", "status": "completed",
                 "output": [{"type": "reasoning", "summary": []},
                            {"type": "message", "role": "assistant", "content": [
                                {"type": "output_text", "text": text if text is not None else json.dumps(SHEET)}]}],
                 "usage": {"input_tokens": 1000, "output_tokens": 500}}, **kw)


OK = {"anthropic": anthropic_ok, "gemini": gemini_ok, "openai": openai_ok}


# ---- the same parsed result from every provider -----------------------------------------

@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_same_sheet_from_every_provider(net, prov):
    net["answers"].append(OK[prov]())
    r = A.ask_for_suggestion(prov, "k" * 30, A.PROVIDERS[prov]["default"], REQ)
    assert r["suggestion"] == A.parse_suggestion(json.dumps(SHEET))
    assert r["provider"] == prov and r["usage"] == {"input_tokens": 1000, "output_tokens": 500}
    assert len(net["sent"]) == 1 and net["sent"][0]["url"].startswith(A.PROVIDERS[prov]["host"] + "/")


def test_anthropic_request_shape(net):
    net["answers"].append(anthropic_ok())
    A.ask_for_suggestion("anthropic", "sk-ant-" + "x" * 30, "claude-sonnet-5-5", REQ)
    s = net["sent"][0]
    assert s["url"] == "https://api.anthropic.com/v1/messages"
    assert s["headers"]["x-api-key"] == "sk-ant-" + "x" * 30 and s["headers"]["anthropic-version"] == A.API_VERSION
    b = s["body"]
    assert b["model"] == "claude-sonnet-5-5" and b["system"] == "SYSTEM PROMPT" and b["max_tokens"] == A.MAX_OUTPUT_TOKENS
    c = b["messages"][0]["content"]
    assert c[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}
    assert c[1] == {"type": "text", "text": "BRIEF TEXT"}
    assert b["output_config"] == {"format": {"type": "json_schema", "schema": A.RESPONSE_SCHEMA}}


def test_gemini_request_shape(net):
    net["answers"].append(gemini_ok())
    r = A.ask_for_suggestion("gemini", "AIza" + "x" * 35, "models/gemini-3.8-flash", REQ)
    s = net["sent"][0]
    assert s["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert s["headers"]["x-goog-api-key"] == "AIza" + "x" * 35 and "authorization" not in s["headers"]
    assert "key=" not in s["url"]                                       # the key never goes in the URL
    b = s["body"]
    assert b["systemInstruction"] == {"parts": [{"text": "SYSTEM PROMPT"}]}
    parts = b["contents"][0]["parts"]
    assert parts[0] == {"inlineData": {"mimeType": "image/png", "data": "iVBORw0KGgo="}} and parts[1] == {"text": "BRIEF TEXT"}
    g = b["generationConfig"]
    assert g["responseMimeType"] == "application/json" and g["responseJsonSchema"] == A.RESPONSE_SCHEMA
    assert g["maxOutputTokens"] == A.MAX_OUTPUT_TOKENS
    assert r["model"] == "gemini-3.8-flash"


def test_openai_request_shape(net):
    net["answers"].append(openai_ok())
    A.ask_for_suggestion("openai", "sk-proj-" + "x" * 30, "gpt-6.2-sol", REQ)
    s = net["sent"][0]
    assert s["url"] == "https://api.openai.com/v1/responses"
    assert s["headers"]["authorization"] == "Bearer sk-proj-" + "x" * 30
    b = s["body"]
    assert b["model"] == "gpt-6.2-sol" and b["instructions"] == "SYSTEM PROMPT" and b["store"] is False
    c = b["input"][0]["content"]
    assert c[0] == {"type": "input_image", "image_url": "data:image/png;base64,iVBORw0KGgo="}
    assert c[1] == {"type": "input_text", "text": "BRIEF TEXT"}
    assert b["text"]["format"] == {"type": "json_schema", "name": "settings_sheet", "schema": A.RESPONSE_SCHEMA, "strict": True}
    assert b["max_output_tokens"] == A.MAX_OUTPUT_TOKENS


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_no_image_sends_text_only(net, prov):
    net["answers"].append(OK[prov]())
    A.ask_for_suggestion(prov, "k" * 30, A.PROVIDERS[prov]["default"], dict(REQ, image=None))
    raw = json.dumps(net["sent"][0]["body"])
    assert "iVBORw0KGgo=" not in raw and "BRIEF TEXT" in raw


def test_gemini_skips_thought_parts_and_counts_thinking(net):
    net["answers"].append(gemini_ok())
    r = A.ask_ai("gemini", "k" * 30, "gemini-3.8-flash", "s", "t")
    assert r["text"] == json.dumps(SHEET) and r["usage"]["output_tokens"] == 500


def test_schema_is_strict_everywhere():
    def walk(n):
        if isinstance(n, dict):
            if n.get("type") == "object":
                assert n["additionalProperties"] is False and set(n["required"]) == set(n["properties"])
            for k in ("minimum", "maximum", "minLength", "maxLength", "nullable"):
                assert k not in n
            for v in n.values():
                walk(v)
    walk(A.RESPONSE_SCHEMA)


# ---- errors a person can act on --------------------------------------------------------

AUTH = {
    "anthropic": (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}),
    "gemini": (400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}),
    "openai": (401, {"error": {"message": "Incorrect API key provided: sk-abc.", "type": "invalid_request_error", "code": "invalid_api_key"}}),
}


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_bad_key(net, prov):
    code, body = AUTH[prov]
    net["answers"].append(lambda url: http_error(url, code, body))
    with pytest.raises(A.AIError) as e:
        A.ask_for_suggestion(prov, "k" * 30, A.PROVIDERS[prov]["default"], REQ)
    assert e.value.kind == "auth" and "rejected the API key" in str(e.value) and "Settings" in str(e.value)


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_rate_limit(net, prov):
    net["answers"].append(lambda url: http_error(url, 429, {"error": {"message": "Too many requests, slow down"}}))
    with pytest.raises(A.AIError) as e:
        A.ask_ai(prov, "k" * 30, "m", "s", "t")
    assert e.value.kind == "rate" and "429" in str(e.value) and "Wait" in str(e.value)


def test_out_of_quota_is_not_called_a_rate_limit(net):
    net["answers"].append(lambda url: http_error(url, 429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.",
                                                                      "type": "insufficient_quota", "code": "insufficient_quota"}}))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("openai", "k" * 30, "gpt-6.2-sol", "s", "t")
    assert e.value.kind == "quota" and "billing" in str(e.value)
    net["answers"].append(lambda url: http_error(url, 429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                                                      "message": "You exceeded your current quota."}}))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("gemini", "k" * 30, "gemini-3.8-flash", "s", "t")
    assert e.value.kind == "quota"


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_timeout(net, prov):
    net["answers"].append(socket.timeout("timed out"))
    with pytest.raises(A.AIError) as e:
        A.ask_ai(prov, "k" * 30, "m", "s", "t")
    assert e.value.kind == "timeout" and f"{A.TIMEOUT_S} s" in str(e.value)
    net["answers"].append(urllib.error.URLError(TimeoutError("timed out")))
    with pytest.raises(A.AIError) as e:
        A.ask_ai(prov, "k" * 30, "m", "s", "t")
    assert e.value.kind == "timeout"


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_malformed_answer(net, prov):
    net["answers"].append(OK[prov](text="Sorry, here are some thoughts but no JSON at all."))
    with pytest.raises(A.AIError) as e:
        A.ask_for_suggestion(prov, "k" * 30, A.PROVIDERS[prov]["default"], REQ)
    assert e.value.kind == "malformed" and "Fly again" in str(e.value)
    net["answers"].append("<html>502 Bad Gateway</html>")              # not JSON at all
    with pytest.raises(A.AIError) as e:
        A.ask_ai(prov, "k" * 30, "m", "s", "t")
    assert e.value.kind == "malformed"


def test_empty_or_cut_off_answers(net):
    net["answers"].append(anthropic_ok(stop_reason="schema_enforcement_failed", content=[]))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("anthropic", "k" * 30, "claude-sonnet-5-6", "s", "t")
    assert e.value.kind == "malformed"
    net["answers"].append({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [{"type": "reasoning"}]})
    with pytest.raises(A.AIError) as e:
        A.ask_ai("openai", "k" * 30, "gpt-6.2-sol", "s", "t")
    assert e.value.kind == "malformed" and "max_output_tokens" in str(e.value)
    net["answers"].append({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]})
    with pytest.raises(A.AIError) as e:
        A.ask_ai("gemini", "k" * 30, "gemini-3.8-flash", "s", "t")
    assert e.value.kind == "malformed" and "MAX_TOKENS" in str(e.value)


def test_refusals(net):
    net["answers"].append(anthropic_ok(stop_reason="refusal", content=[]))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("anthropic", "k" * 30, "m", "s", "t")
    assert e.value.kind == "refused"
    net["answers"].append({"promptFeedback": {"blockReason": "SAFETY"}})
    with pytest.raises(A.AIError) as e:
        A.ask_ai("gemini", "k" * 30, "m", "s", "t")
    assert e.value.kind == "refused" and "SAFETY" in str(e.value)
    net["answers"].append({"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "can't help"}]}]})
    with pytest.raises(A.AIError) as e:
        A.ask_ai("openai", "k" * 30, "m", "s", "t")
    assert e.value.kind == "refused"


@pytest.mark.parametrize("prov,code,body", [
    ("anthropic", 404, {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-nope"}}),
    ("gemini", 404, {"error": {"code": 404, "message": "models/gemini-nope is not found for API version v1beta", "status": "NOT_FOUND"}}),
    ("openai", 400, {"error": {"message": "The requested model 'gpt-nope' does not exist.", "type": "invalid_request_error", "code": "model_not_found"}}),
])
def test_unknown_model(net, prov, code, body):
    net["answers"].append(lambda url: http_error(url, code, body))
    with pytest.raises(A.AIError) as e:
        A.ask_ai(prov, "k" * 30, "nope", "s", "t")
    assert e.value.kind == "model" and '"nope"' in str(e.value)


def test_busy_and_network_and_blocked(net):
    net["answers"].append(lambda url: http_error(url, 529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("anthropic", "k" * 30, "m", "s", "t")
    assert e.value.kind == "busy"
    net["answers"].append(urllib.error.URLError("Name or service not known"))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("openai", "k" * 30, "m", "s", "t")
    assert e.value.kind == "network" and "OpenAI" in str(e.value)
    net["answers"].append(PermissionError("audit: network denied"))
    with pytest.raises(A.AIError) as e:
        A.ask_ai("gemini", "k" * 30, "m", "s", "t")
    assert e.value.kind == "blocked" and "generativelanguage.googleapis.com" in str(e.value)


@pytest.mark.parametrize("prov", ["anthropic", "gemini", "openai"])
def test_schema_refused_retries_once_without_it(net, prov):
    net["answers"].append(lambda url: http_error(url, 400, {"error": {"message": "Invalid schema for response_format 'settings_sheet'"}}))
    net["answers"].append(OK[prov]())
    r = A.ask_for_suggestion(prov, "k" * 30, A.PROVIDERS[prov]["default"], REQ)
    assert r["suggestion"]["summary"] == "needs a brim" and len(net["sent"]) == 2
    first, second = json.dumps(net["sent"][0]["body"]), json.dumps(net["sent"][1]["body"])
    assert '"additionalProperties"' in first and '"additionalProperties"' not in second


def test_cost_estimates():
    u = {"input_tokens": 1_000_000, "output_tokens": 100_000}
    assert A.estimate_cost("claude-sonnet-5-5", u) == 3.0
    assert A.estimate_cost("gpt-6.2-sol", u, "openai") == 3.0
    assert A.estimate_cost("gemini-3.8-flash", u, "gemini", "2026-12-31") == 1.125
    assert A.estimate_cost("gemini-3.8-flash", u, "gemini", "2027-01-01") == 2.25   # Google's announced rise
    assert A.estimate_cost("gemini-3.5-flash-lite", u, "gemini") == 0.55
    assert A.estimate_cost("gemini-4-argon", u, "gemini") is None              # no listed price: no line rather than a guess
    assert A.estimate_cost("my-fine-tune", u, "openai") is None


# ---- settings: provider, key per provider, model override --------------------------------

def test_old_config_still_reads_as_anthropic():
    c = {"api_key": "sk-ant-" + "a" * 30, "model": "claude-sonnet-5", "house": {}}
    assert A.key_for(c, "anthropic", {}) == ("sk-ant-" + "a" * 30, "saved")
    assert A.model_for(c, "anthropic") == "claude-sonnet-5"                  # kept, shown as a custom name
    assert A.provider_of(c.get("provider")) == "anthropic"
    v = {p["id"]: p for p in A.provider_views(c, {})}
    assert v["anthropic"]["custom"] and not v["gemini"]["key_set"]


def test_keys_and_models_per_provider():
    c = {"api_key": "sk-ant-" + "a" * 30}
    assert A.apply_ai_settings(c, {"provider": "gemini", "key": "AIza" + "g" * 35, "model": "gemini-3.5-flash-lite"}) is None
    assert c["provider"] == "gemini" and "api_key" not in c
    assert c["keys"] == {"anthropic": "sk-ant-" + "a" * 30, "gemini": "AIza" + "g" * 35}
    assert A.model_for(c, "gemini") == "gemini-3.5-flash-lite" and A.model_for(c, "openai") == "gpt-6.2-sol"
    assert A.apply_ai_settings(c, {"provider": "openai", "key": "", "model": "gpt-6.1-terra"}) is None  # blank key keeps none
    assert A.key_for(c, "openai", {}) == ("", None) and A.key_for(c, "openai", {"OPENAI_API_KEY": "sk-env"}) == ("sk-env", "env")
    assert A.key_for(c, "gemini", {"GEMINI_API_KEY": "env"})[1] == "saved"   # saved key wins over the environment
    assert A.key_for({}, "gemini", {"GOOGLE_API_KEY": "gk"}) == ("gk", "env")
    A.clear_key(c, "gemini")
    assert "gemini" not in c["keys"] and "anthropic" in c["keys"]


def test_settings_refuse_wrong_keys_and_odd_model_names():
    c = {}
    assert "start with sk-ant-" in A.apply_ai_settings(c, {"provider": "anthropic", "key": "sk-proj-" + "x" * 30})
    assert "OpenAI" in A.apply_ai_settings(c, {"provider": "openai", "key": "AIza" + "x" * 35})
    assert A.apply_ai_settings(c, {"provider": "gemini", "key": "has spaces in it, not a key"})
    assert A.apply_ai_settings(c, {"provider": "openai", "model": "gpt 6; rm -rf"})
    assert c == {}                                                            # nothing half-saved
    assert A.apply_ai_settings(c, {"provider": "openai", "model": "ft:gpt-6.2-sol:acme:shop:abc123"}) is None
    assert A.apply_ai_settings(c, {"provider": "nonsense"}) is None and c["provider"] == "openai"   # unknown: keep the saved one


def test_network_permission_follows_saved_provider(tmp_path):
    plugdir = tmp_path / "orca_plugins" / "ai_settings_advisor"
    plugdir.mkdir(parents=True)
    f = plugdir / "ai_settings_advisor.py"
    f.write_text("")
    assert A.saved_provider(str(f)) == "anthropic"                            # no config yet
    cfg = {"some-other-plugin": {"Script": {"Other": {"provider": "openai"}}},   # not ours: no house rules
           "ai_settings_advisor.py": {"Script": {"AI Settings Advisor": {"config": json.dumps(
               {"provider": "gemini", "keys": {"gemini": "x"}, "house": {}}), "version": "0.4.0"}}}}
    (tmp_path / "orca_plugins" / "config.json").write_text(json.dumps(cfg))
    assert A.saved_provider(str(f)) == "gemini"
    assert A.PROVIDERS[A.saved_provider(str(f))]["host"] == "https://generativelanguage.googleapis.com"
    (tmp_path / "orca_plugins" / "config.json").write_text("{broken")
    assert A.saved_provider(str(f)) == "anthropic"


def test_build_request_is_provider_neutral():
    g = {"name": "cube", "facts": {"ok": False, "reason": "test"}, "objects": [], "ps": {}, "plate": {"n": 1, "of": 1},
         "thumb": "iVBORw0KGgo=", "thumb_name": "Metadata/plate_1.png"}
    a = A.build_request(g, A.house_conf({}), {"flexi": False}, "claude-sonnet-5-5")
    o = A.build_request(g, A.house_conf({}), {"flexi": False}, "claude-sonnet-5-5", "openai")
    assert a["image"] == "iVBORw0KGgo=" and a["text"].startswith("Above: the plate render") and a["system"] == o["system"]
    assert a["text"] == a["content"][1]["text"] and a["key"] != o["key"]
    assert A.build_request(dict(g, thumb=None), A.house_conf({}), {"flexi": False}, "m")["image"] is None
