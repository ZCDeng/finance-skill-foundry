"""Run the native renderer's delivery checks against public AgentScope events."""
import json
from pathlib import Path
import subprocess


def test_verified_terminal_text_is_visible_outside_closed_tool_details():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["node", "node_modules/vitest/vitest.mjs", "run", "tests/conversation.test.tsx",
         "--testNamePattern", "terminal delivery", "--reporter=json"],
        cwd=root / "app", capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads(result.stdout)
    assert report["numFailedTests"] == 0
    assert report["numPassedTests"] >= 14
