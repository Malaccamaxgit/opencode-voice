import json
import shutil
import subprocess
import time

import pytest


def _api(*args):
    executable = shutil.which("opencode") or "opencode"
    result = subprocess.run(
        [executable, "api", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{args[:2]}: {result.stdout[:200]} {result.stderr[:200]}")
    output = result.stdout.strip()
    return json.loads(output) if output else None


@pytest.mark.integration
@pytest.mark.opencode
def test_real_session_prompt_id_correlates_with_user_message_and_final_answer():
    created = _api("POST", "/api/session", "-d", json.dumps({"title": "Voice contract test"}))
    session_id = created.get("data", created)["id"]
    try:
        before = _api("GET", f"/api/session/{session_id}/message", "--param", "limit=100", "--param", "order=desc")
        assert before["data"] == []
        sent = _api("POST", f"/api/session/{session_id}/prompt", "-d", json.dumps({"text": "Reply with exactly: ok"}))
        prompt_id = sent.get("data", sent)["id"]
        assert prompt_id
        messages = []
        deadline = time.time() + 40
        while time.time() < deadline:
            time.sleep(0.4)
            page = _api("GET", f"/api/session/{session_id}/message", "--param", "limit=100", "--param", "order=desc")
            messages = page["data"]
            assistants = [item for item in messages if item.get("type") == "assistant"]
            if assistants and assistants[0].get("finish") in ("stop", "error", "content-filter"):
                break
        user_index = next(
            index for index, item in enumerate(messages) if item.get("type") == "user" and item.get("id") == prompt_id
        )
        newer = messages[:user_index]
        answers = [item for item in newer if item.get("type") == "assistant" and item.get("finish") == "stop"]
        assert answers
        text = "\n".join(
            part.get("text", "") for part in answers[0].get("content", []) if part.get("type") == "text"
        ).strip()
        assert text.lower() == "ok"
        assert all(item.get("type") != "user" for item in newer)
    finally:
        _api("DELETE", f"/api/session/{session_id}")
