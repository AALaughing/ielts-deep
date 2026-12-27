"""Verify the Codex adapter emits fields supported by the installed protocol."""
from __future__ import annotations

import io
import json
import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from speaking.codex_client import _run_prompt


class _CaptureInput:
    def __init__(self):
        self.lines = []
        self.closed = False

    def write(self, value):
        self.lines.append(value)

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def getvalue(self):
        return "".join(self.lines)


class _FakeProcess:
    def __init__(self):
        self.stdin = _CaptureInput()
        messages = [
            {"id": 0, "result": {}},
            {"id": 1, "result": {"thread": {"id": "ephemeral-thread"}}},
            {"id": 2, "result": {"turn": {"id": "turn-1"}}},
            {"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": "IELTS_LOCAL_CODEX_OK"}}},
            {"method": "turn/completed", "params": {"turn": {"status": "completed"}}},
        ]
        self.stdout = io.StringIO("".join(json.dumps(item) + "\n" for item in messages))

    def wait(self, timeout=None):
        return 0


class SpeakingCodexProtocolTests(TestCase):
    def test_app_server_request_is_ephemeral_read_only_and_has_no_execution_environment(self):
        process = _FakeProcess()
        with tempfile.TemporaryDirectory(prefix="speaking-codex-") as temp_dir:
            coach_dir = Path(temp_dir) / "coach"
            with patch.dict(os.environ, {"CODEX_BIN": "codex-test"}), patch(
                "speaking.codex_client.subprocess.Popen", return_value=process
            ) as popen:
                result = _run_prompt("safe prompt", coach_dir)

        self.assertEqual(result, "IELTS_LOCAL_CODEX_OK")
        argv = popen.call_args.args[0]
        self.assertEqual(argv[-2:], ["app-server", "--stdio"])
        requests = [json.loads(line) for line in process.stdin.getvalue().splitlines()]
        initialize = next(item for item in requests if item.get("method") == "initialize")
        start_thread = next(item for item in requests if item.get("method") == "thread/start")
        start_turn = next(item for item in requests if item.get("method") == "turn/start")
        self.assertTrue(initialize["params"]["capabilities"]["experimentalApi"])
        self.assertTrue(start_thread["params"]["ephemeral"])
        self.assertEqual(start_thread["params"]["approvalPolicy"], "never")
        self.assertEqual(start_thread["params"]["sandbox"], "read-only")
        self.assertEqual(start_thread["params"]["environments"], [])
        self.assertEqual(start_turn["params"]["environments"], [])
        self.assertEqual(start_thread["params"]["runtimeWorkspaceRoots"], [str(coach_dir.resolve())])
        self.assertEqual(start_turn["params"]["runtimeWorkspaceRoots"], [str(coach_dir.resolve())])
        self.assertEqual(start_turn["params"]["sandboxPolicy"], {"type": "readOnly"})

