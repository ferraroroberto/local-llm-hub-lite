"""Settings › Startup: which models come up with the hub, saved to the local overlay."""

from __future__ import annotations

import yaml
from fastapi.testclient import TestClient

from src import model_registry
from src.process import startup_policy

CONFIG = {
    "hub": {"port": 8020},
    "hosts": {"pc": {"enabled": ["qwen", "qwen_virtual", "whisp"]}},
    "models": {
        "qwen": {"display_name": "qwen3.5-4b", "backend": "openai", "engine": "llama-server", "port": 8021},
        "qwen_virtual": {"display_name": "qwen-nothink", "backend": "openai", "port": 8021, "virtual": True},
        "whisp": {"display_name": "whisper", "backend": "whisper", "engine": "whisper-server", "port": 8022,
                  "startup": "on_demand"},
        "disabled": {"display_name": "gemma", "backend": "openai", "port": 8023},
    },
}


def test_rows_are_the_launchable_models_with_their_policy(write_config):
    write_config(CONFIG)
    rows = startup_policy.startup_rows()
    assert [(r["id"], r["name"], r["with_hub"]) for r in rows] == [("qwen", "qwen3.5-4b", True),
                                                                  ("whisp", "whisper", False)]


def test_a_flip_is_saved_to_the_overlay_and_keeps_its_header_and_other_keys(write_config):
    cfg = write_config(CONFIG)
    overlay = cfg.with_name("models.local.yaml")
    overlay.write_text("# this PC's own choices\nhosts:\n  pc:\n    vram_mb: 8192\n", encoding="utf-8")

    rows = startup_policy.set_with_hub("qwen", False)

    assert {r["id"]: r["with_hub"] for r in rows} == {"qwen": False, "whisp": False}
    text = overlay.read_text(encoding="utf-8")
    assert text.startswith("# this PC's own choices\n")
    saved = yaml.safe_load(text)
    assert saved["hosts"]["pc"]["vram_mb"] == 8192
    assert saved["models"]["qwen"] == {"startup": "on_demand"}
    # The tracked registry is untouched, and the next boot's autostart set follows the overlay.
    assert yaml.safe_load(cfg.read_text(encoding="utf-8"))["models"]["qwen"].get("startup") is None
    assert model_registry.desired_model_ids() == []

    startup_policy.set_with_hub("whisp", True)
    assert model_registry.desired_model_ids() == ["whisp"]


def test_the_route_refuses_a_model_this_machine_does_not_launch(write_config):
    from src.server import app

    write_config(CONFIG)
    client = TestClient(app)
    assert client.patch("/admin/api/startup", json={"id": "qwen_virtual", "with_hub": False}).status_code == 404
    assert client.patch("/admin/api/startup", json={"id": "disabled", "with_hub": True}).status_code == 404
    body = client.get("/admin/api/startup").json()
    assert [m["id"] for m in body["models"]] == ["qwen", "whisp"]


def test_the_route_saves_one_flip(write_config):
    from src.server import app

    cfg = write_config(CONFIG)
    body = TestClient(app).patch("/admin/api/startup", json={"id": "whisp", "with_hub": True}).json()
    assert body["ok"] is True
    assert {m["id"]: m["with_hub"] for m in body["models"]}["whisp"] is True
    assert yaml.safe_load(cfg.with_name("models.local.yaml").read_text(encoding="utf-8")) == {
        "models": {"whisp": {"startup": "eager"}}}


def test_an_overlay_that_is_not_a_mapping_is_refused_and_left_alone(write_config):
    from src.server import app

    cfg = write_config(CONFIG)
    overlay = cfg.with_name("models.local.yaml")
    overlay.write_text("- a list\n", encoding="utf-8")
    response = TestClient(app).patch("/admin/api/startup", json={"id": "qwen", "with_hub": False})
    assert response.status_code == 409
    assert "must be a YAML mapping" in response.json()["detail"]
    assert overlay.read_text(encoding="utf-8") == "- a list\n"
