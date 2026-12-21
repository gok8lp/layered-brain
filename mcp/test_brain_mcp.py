"""Talks to the real server process over stdio, with a copy of the demo vault."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO = HERE.parent / "demo"


@unittest.skipUnless(DEMO.is_dir(), "the demo vault is only in the repository")
class BrainMcpTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        shutil.copytree(DEMO, home / "vault")
        env = {k: v for k, v in os.environ.items() if not k.startswith("HAFIZA_")}
        env.update(HOME=str(home), HAFIZA_VAULT=str(home / "vault"), HAFIZA_MEMORY_DIR="memory",
                   HAFIZA_AYAR=str(home / "none"), HAFIZA_DURUM=str(home / "state"))
        self.server = subprocess.Popen([sys.executable, str(HERE / "brain_mcp.py")], env=env, text=True,
                                       encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.stop)
        self.next_id = 0

    def stop(self):
        self.server.stdin.close()
        self.server.wait(10)
        self.server.stdout.close()

    def send(self, text):
        self.server.stdin.write(text + "\n")
        self.server.stdin.flush()

    def ask(self, method, **params):
        self.next_id += 1
        self.send(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}))
        answer = json.loads(self.server.stdout.readline())
        self.assertEqual(answer["id"], self.next_id)
        return answer

    def tool(self, name, **arguments):
        result = self.ask("tools/call", name=name, arguments=arguments)["result"]
        return result["content"][0]["text"], result["isError"]

    def test_handshake(self):
        result = self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={})["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.send('{"jsonrpc": "2.0", "method": "notifications/initialized"}')  # must get no answer
        names = [t["name"] for t in self.ask("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["brain_search", "brain_open", "brain_write", "brain_handoff"])
        self.assertEqual(self.ask("ping")["result"], {})
        newer = self.ask("initialize", protocolVersion="2099-01-01")["result"]["protocolVersion"]
        self.assertEqual(newer, "2025-11-25")

    def test_write_then_search(self):
        self.assertEqual(self.tool("brain_search", query="snapshots"), ("No results.", False))
        text, is_error = self.tool("brain_write", topic="Backup", text="Restic keeps 7 daily snapshots", source="docs/b.md")
        self.assertFalse(is_error, text)
        text, _ = self.tool("brain_search", query="snapshots")
        self.assertIn("Restic keeps 7 daily snapshots", text)
        self.assertIn("docs/b.md", text)

    def test_secret_is_refused(self):
        text, is_error = self.tool("brain_write", topic="X", text="password: hunter2secret99", source="s")
        self.assertTrue(is_error)
        self.assertNotIn("hunter2", text)

    def test_open_and_handoff(self):
        self.assertIn("### NotePulse", self.tool("brain_open", title="NotePulse")[0])
        text, is_error = self.tool("brain_handoff", agent="worker", task="review backup")
        self.assertFalse(is_error)
        self.assertIn("Home server backup", text)

    def test_values_are_not_options(self):
        text, is_error = self.tool("brain_write", topic="--dogrulandi", text="--help is a flag", source="-s")
        self.assertFalse(is_error, text)
        self.assertNotIn("usage", self.tool("brain_search", query="--help")[0])
        self.assertNotIn("usage", self.tool("brain_handoff", agent="--kaydet", task="--butce")[0])

    def test_bad_input_keeps_the_server_alive(self):
        self.send("not json")
        self.assertEqual(json.loads(self.server.stdout.readline())["error"]["code"], -32700)
        self.send("[]")
        self.assertEqual(json.loads(self.server.stdout.readline())["error"]["code"], -32600)
        self.assertEqual(self.ask("resources/list")["error"]["code"], -32601)
        self.assertEqual(self.ask("tools/call", name="rm", arguments={})["error"]["code"], -32602)
        self.assertEqual(self.tool("brain_search", query=" "), ("'query' must be a non-empty text.", True))
        self.assertTrue(self.tool("brain_search")[1])
        self.assertEqual(self.ask("ping")["result"], {})


if __name__ == "__main__":
    unittest.main()
