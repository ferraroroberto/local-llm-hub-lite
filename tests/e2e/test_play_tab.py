"""End-to-end test for the Play tab: the mode switch, each mode's composer and result.

The model list, the send and the transcribe endpoints are route-intercepted,
so the answers are known and no backend runs.

What this locks in:
  * Chat is the first mode; its result card is one placeholder sentence until
    a reply lands, then shows the reply and its token usage;
  * a max-tokens preset fills the number field, and the field presses the
    matching preset;
  * Transcribe shows its own composer and result and hides Chat's, Chat's
    reply survives the round trip, and the mode is remembered on a reload;
  * with no transcription model the Transcribe composer shows its empty state;
  * on a wide window the composer and its result sit side by side, and in dark
    mode the reply pane is not the true-black inset.
"""

from __future__ import annotations

import json

from tests.e2e._surface import surface

MODELS = {
    "models": [{"id": "chat_model", "display_name": "Chat Model", "backend": "openai", "aliases": []}],
    "transcribe_models": [{"id": "speech_model", "display_name": "Speech Model", "backend": "whisper", "aliases": []}],
}
REPLY = {"text": "e2e reply text", "usage": {"input_tokens": 7, "output_tokens": 3}}
TRANSCRIPT = {"text": "e2e transcript text", "served_model": "speech_model"}
TRUE_BLACK = "rgb(1, 4, 9)"


def _json(body):
    return lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _open_play(page, admin_url, models=MODELS):
    page.route("**/admin/api/playground/models", _json(models))
    page.route("**/admin/api/playground/send", _json(REPLY))
    page.route("**/admin/api/playground/transcribe", _json(TRANSCRIPT))
    page.goto(admin_url, wait_until="load")
    # The mode is remembered across tests in the shared browser context.
    page.evaluate("localStorage.removeItem('llmhub.playground.mode')")
    page.reload(wait_until="load")
    page.click("#tabPlayground")
    page.wait_for_function(
        "document.getElementById('playgroundModel').options.length > 0", timeout=10000)


def test_play_modes_composer_and_result(page, admin_url):
    page.set_viewport_size({"width": 390, "height": 844})
    _open_play(page, admin_url)

    # Chat first: its composer and its empty result; Transcribe's are hidden.
    assert page.get_attribute('#playMode [data-mode="chat"]', "aria-pressed") == "true"
    assert page.is_visible("#chatCard") and page.is_hidden("#transcribeCard")
    assert page.is_visible("#chatResult [data-empty]")
    assert page.is_hidden("#playgroundReply")
    assert page.inner_text("#playHeadLine") == "Chat · 1 model"
    surface(page, "playground.screen")
    surface(page, "playground.mode")

    # A preset fills the number field; the field presses the matching preset.
    page.click("#playgroundMore > summary")
    page.click('#playgroundMaxTokensSeg [data-value="2048"]')
    assert page.input_value("#playgroundMaxTokens") == "2048"
    page.fill("#playgroundMaxTokens", "256")
    assert page.get_attribute('#playgroundMaxTokensSeg [data-value="256"]', "aria-pressed") == "true"
    assert page.get_attribute('#playgroundMaxTokensSeg [data-value="2048"]', "aria-pressed") == "false"
    surface(page, "playground.more-options")

    # Send: the reply and its usage replace the placeholder.
    page.fill("#playgroundPrompt", "hello")
    page.click("#playgroundSendBtn")
    page.wait_for_function(
        "document.getElementById('playgroundReply').textContent === 'e2e reply text'", timeout=5000)
    assert page.is_hidden("#chatResult [data-empty]")
    assert page.is_visible("#playgroundReply")
    assert "7" in page.inner_text("#playgroundUsage")
    surface(page, "playground.chat")
    surface(page, "playground.chat-result")

    # Transcribe: its own composer and empty result; Chat's are hidden.
    page.click('#playMode [data-mode="transcribe"]')
    assert page.is_hidden("#chatCard") and page.is_hidden("#chatResult")
    assert page.is_visible("#transcribeCard") and page.is_visible("#transcribeResultCard [data-empty]")
    assert page.is_hidden("#transcribeNone")
    assert page.inner_text("#playHeadLine") == "Transcribe · 1 model"
    page.set_input_files("#transcribeFile", files=[
        {"name": "clip.wav", "mimeType": "audio/wav", "buffer": b"RIFF0000WAVE"}])
    assert page.inner_text("#transcribeFileName") == "clip.wav"
    page.click("#transcribeBtn")
    page.wait_for_function(
        "document.getElementById('transcribeResult').textContent === 'e2e transcript text'", timeout=5000)
    assert page.inner_text("#transcribeServedModel") == "served by speech_model"
    surface(page, "playground.transcribe")
    surface(page, "playground.transcribe-result")

    # Back to Chat: its reply survived the switch.
    page.click('#playMode [data-mode="chat"]')
    assert page.inner_text("#playgroundReply") == "e2e reply text"

    # The mode is remembered on a reload.
    page.click('#playMode [data-mode="transcribe"]')
    page.reload(wait_until="load")
    page.click("#tabPlayground")
    page.wait_for_function(
        "document.getElementById('playgroundModel').options.length > 0", timeout=10000)
    assert page.get_attribute('#playMode [data-mode="transcribe"]', "aria-pressed") == "true"
    assert page.is_visible("#transcribeCard") and page.is_hidden("#chatCard")
    page.evaluate("localStorage.removeItem('llmhub.playground.mode')")


def test_play_no_transcription_model(page, admin_url):
    page.set_viewport_size({"width": 390, "height": 844})
    _open_play(page, admin_url, models={"models": MODELS["models"], "transcribe_models": []})
    page.click('#playMode [data-mode="transcribe"]')
    page.wait_for_selector("#transcribeNone", state="visible", timeout=5000)
    assert page.is_hidden("#transcribeBtn")
    assert page.inner_text("#playHeadLine") == "No transcription model"
    surface(page, "playground.transcribe-none")
    page.evaluate("localStorage.removeItem('llmhub.playground.mode')")


def test_play_wide_side_by_side_and_dark_reply_pane(page, admin_url):
    page.set_viewport_size({"width": 1440, "height": 900})
    _open_play(page, admin_url)
    composer = page.locator("#chatCard").bounding_box()
    result = page.locator("#chatResult").bounding_box()
    assert result["x"] > composer["x"] + composer["width"] - 1, (composer, result)
    assert abs(result["y"] - composer["y"]) < 2, (composer, result)

    page.fill("#playgroundPrompt", "hello")
    page.click("#playgroundSendBtn")
    page.wait_for_function(
        "document.getElementById('playgroundReply').textContent === 'e2e reply text'", timeout=5000)
    theme = page.get_attribute("html", "data-theme") or "light"
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    bg = page.evaluate("getComputedStyle(document.getElementById('playgroundReply')).backgroundColor")
    card = page.evaluate("getComputedStyle(document.getElementById('chatResult')).backgroundColor")
    page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
    assert bg != TRUE_BLACK and bg == card, (bg, card)
