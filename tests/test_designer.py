"""AI furniture designer tests.

Most tests feed *mocked* model answers through the real normalizing code. One
test (`test_real_local_model`) calls the actual local Ollama model and is
skipped when it isn't running.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from stageai import designer, storage
from stageai.designer import ChatRequest, DesignSpec, apply_prompt_hints, normalize, to_hex
from stageai.models import Scene
from stageai.server import app

ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_units_colours_and_defaults_are_normalized():
    spec, notes = normalize({"name": "Table", "type": "dining table", "width": 1600, "height": 750, "depth": 900,
                             "material": "wood", "colors": {"main": "oak", "secondary": "black"}, "options": {"drawers": 99}})
    assert spec.type == "table" and (spec.width, spec.height, spec.depth) == (1.6, 0.75, 0.9)
    assert spec.colors.main == "#c19a6b" and spec.colors.secondary == "#222222"
    assert spec.options.drawers == 8
    assert any("millimetres" in n for n in notes) and any("drawers limited" in n for n in notes)


def test_missing_sizes_use_typical_values_and_say_so():
    spec, notes = normalize({"type": "sofa", "colors": {}})
    assert (spec.width, spec.height, spec.depth) == designer.DEFAULT_DIMS["sofa"]
    assert any("typical" in n for n in notes)


def test_custom_parts_are_grounded_and_centred():
    raw = {"name": "Piano", "type": "custom", "parts": [
        {"name": "Body", "shape": "box", "size": [150, 100, 60], "position": [500, 50, 300], "color": "black"},
        {"name": "Leg", "shape": "cylinder", "size": [10, 60, 10], "position": [500, -30, 300], "color": "black"}]}
    spec, notes = normalize(raw)
    assert spec.type == "custom" and len(spec.parts) == 2
    assert min(p.position[1] - p.size[1] / 2 for p in spec.parts) == pytest.approx(0, abs=1e-6)
    assert abs(sum(p.position[0] for p in spec.parts)) < 1e-6
    assert any("centimetres" in n for n in notes) and any("floor" in n for n in notes)


def test_custom_without_parts_is_an_error():
    with pytest.raises(designer.DesignerError):
        normalize({"type": "custom", "parts": []})


def test_unknown_type_falls_back_to_parts():
    spec, notes = normalize({"type": "spaceship", "parts": [{"shape": "box", "size": [1, 1, 1], "position": [0, 0.5, 0], "color": "#ffffff"}]})
    assert spec.type == "custom" and any("Unknown type" in n for n in notes)


def test_prompt_hints_beat_model_guesses():
    spec, _ = normalize({"type": "table", "width": 1.6, "height": 0.75, "depth": 0.9, "options": {"top_shape": "rect"}})
    notes: list[str] = []
    spec = apply_prompt_hints(spec, "a round oak dining table for 4", notes)
    assert spec.options.top_shape == "round" and spec.width == spec.depth == 1.1
    spec2, _ = normalize({"type": "cabinet", "options": {"drawers": 2}})
    assert apply_prompt_hints(spec2, "white dresser with six drawers", []).options.drawers == 6
    spec3, _ = normalize({"type": "chair", "options": {"arms": True}})
    assert apply_prompt_hints(spec3, "armless dining chair", []).options.arms is False


def test_refinement_keeps_unmentioned_choices():
    base, _ = normalize({"type": "table", "width": 1.1, "height": 0.75, "depth": 1.1, "colors": {"main": "#a66b4a"},
                         "options": {"top_shape": "round", "legs": "pedestal"}})
    # the model forgets options and dims; only the colour changed
    spec, _ = normalize({"name": "Darker table", "colors": {"main": "walnut"}}, base)
    assert spec.type == "table" and spec.options.top_shape == "round" and spec.options.legs == "pedestal"
    assert spec.width == 1.1 and spec.colors.main == "#6b4a32"


def test_chat_flow_with_mocked_model(monkeypatch):
    """Mocked LLM: checks the request carries the current design and that earlier
    wishes ("round") survive a refinement where the model drops them."""
    seen = []

    def fake_llm(messages, schema=None):
        seen.append(messages)
        if len(seen) == 1:
            return {"name": "Oak table", "type": "table", "width": 1.6, "height": 0.75, "depth": 0.9,
                    "material": "wood", "colors": {"main": "oak"}, "options": {"top_shape": "rect"}, "summary": "Made it."}
        return {"name": "Oak table", "type": "table", "width": 1.1, "height": 0.75, "depth": 1.1, "material": "wood",
                "colors": {"main": "walnut"}, "options": {"top_shape": "rect"}, "summary": "Darker now."}

    monkeypatch.setattr(designer, "call_llm", fake_llm)
    r1 = designer.design(ChatRequest(messages=[{"role": "user", "content": "round oak table for 4"}]))
    assert r1["spec"]["options"]["top_shape"] == "round" and r1["reply"] == "Made it."
    r2 = designer.design(ChatRequest(messages=[{"role": "user", "content": "round oak table for 4"},
                                               {"role": "assistant", "content": "Made it."},
                                               {"role": "user", "content": "make it darker"}], current=r1["spec"]))
    assert "CURRENT design" in seen[-1][-1]["content"]
    assert r2["spec"]["options"]["top_shape"] == "round" and r2["spec"]["colors"]["main"] == "#6b4a32"


def test_unavailable_model_gives_actionable_error(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(designer, "OLLAMA_URL", "http://127.0.0.1:9")
    st = client.get("/api/designer/status").json()
    assert st["available"] is False and "ollama" in st["fix"].lower()
    r = client.post("/api/designer/chat", json={"messages": [{"role": "user", "content": "a chair"}]}, headers=ORIGIN)
    assert r.status_code == 503 and r.json()["error"]["code"] == "llm_unavailable" and r.json()["error"]["fix"]


def test_library_and_scene_round_trip(client):
    spec, _ = normalize({"name": "Walnut nightstand", "type": "cabinet", "width": 0.5, "height": 0.55, "depth": 0.4,
                         "colors": {"main": "walnut"}, "options": {"drawers": 2}})
    item = client.post("/api/library", json={"spec": spec.model_dump(), "prompt": "nightstand"}, headers=ORIGIN).json()
    assert any(i["id"] == item["id"] for i in client.get("/api/library").json()["items"])
    pid = storage.create_project(Scene(name="AI room"))
    obj = {"id": "d1", "name": spec.name, "kind": "design", "group": "furniture", "position": [0, 0, 0], "rotation": 0,
           "dimensions": [0.5, 0.55, 0.4], "color": spec.colors.main, "design": spec.model_dump()}
    assert client.put(f"/api/projects/{pid}", json={"scene": {"name": "AI room", "objects": [obj]}}, headers=ORIGIN).status_code == 200
    saved = client.get(f"/api/projects/{pid}").json()["scene"]["objects"][0]
    assert saved["design"]["options"]["drawers"] == 2
    bad = dict(obj, design={"type": "table", "width": -1})
    r = client.put(f"/api/projects/{pid}", json={"scene": {"name": "x", "objects": [bad]}}, headers=ORIGIN)
    assert r.status_code == 422
    assert client.delete(f"/api/library/{item['id']}", headers=ORIGIN).status_code == 200
    assert client.delete("/api/library/../../etc", headers=ORIGIN).status_code in (404, 405)


def test_named_colour_parsing():
    assert to_hex("Light Oak wood", "#000000") == "#d3b48a"
    assert to_hex("#ABC", "#000000") == "#aabbcc"
    assert to_hex("nonsense", "#123456") == "#123456"


@pytest.mark.skipif(not designer.status()["available"], reason="local Ollama model not running")
def test_real_local_model():
    """Real: the actual local model designs a piece end to end."""
    r = designer.design(ChatRequest(messages=[{"role": "user", "content": "white dresser with 6 drawers"}]))
    spec = DesignSpec.model_validate(r["spec"])
    assert spec.type == "cabinet" and spec.options.drawers == 6
    assert 0.5 < spec.width < 2.5 and 0.5 < spec.height < 1.6


def test_groq_used_when_key_set(monkeypatch):
    """With a key, calls go to Groq's OpenAI-style API in JSON mode, schema in the system message."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    sent = {}

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"content": '{"name": "Oak table", "type": "table"}'}}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, body=json, headers=headers)
        return R()

    monkeypatch.setattr(designer.requests, "post", fake_post)
    out = designer.call_llm([{"role": "system", "content": "sys"}, {"role": "user", "content": "oak table"}])
    assert out["type"] == "table"
    assert sent["url"].startswith("https://api.groq.com/") and sent["headers"]["Authorization"] == "Bearer test-key"
    assert sent["body"]["response_format"] == {"type": "json_object"}
    assert "JSON schema" in sent["body"]["messages"][0]["content"]
    assert designer.active_model().startswith("groq/")


def test_groq_rate_limit_is_clear(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    class R:
        status_code = 429
        text = "rate limit"

    monkeypatch.setattr(designer.requests, "post", lambda *a, **k: R())
    with pytest.raises(designer.DesignerError) as e:
        designer.call_llm([{"role": "user", "content": "chair"}])
    assert e.value.code == "rate_limited" and e.value.status == 429
