import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Registry(unittest.TestCase):
    def test_package_ownership_and_launch(self):
        package = json.loads((ROOT/"package.json").read_text())
        server = json.loads((ROOT/"server.json").read_text())
        self.assertEqual(package["name"], "context-duet")
        self.assertEqual(package["mcpName"], "io.github.seongwon030/contextduet")
        self.assertEqual(server["title"], "ContextDuet")
        self.assertIn(server["title"].casefold(), server["name"].casefold())
        self.assertEqual(server["name"], package["mcpName"])
        self.assertEqual(server["version"], package["version"])
        entry, = server["packages"]
        self.assertEqual(entry["registryType"], "npm")
        self.assertEqual(entry["identifier"], package["name"])
        self.assertEqual(entry["version"], package["version"])
        self.assertEqual(entry["transport"]["type"], "stdio")
        self.assertEqual(entry["packageArguments"], [{"type":"positional","value":"mcp"}])
        self.assertEqual(self.launch("mcp"), server["version"])

    def test_mcp_without_installation(self):
        self.launch("mcp")

    def launch(self, *args):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            repo = home/"sample"
            subprocess.run(["git", "init", "-q", repo], check=True)
            requests = [{"id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}},
                        {"method":"notifications/initialized"}, {"id":2,"method":"tools/list"},
                        {"id":3,"method":"tools/call","params":{"name":"list","arguments":{}}}]
            data = "".join(json.dumps(dict(jsonrpc="2.0", **r)) + "\n" for r in requests)
            p = subprocess.run([sys.executable, "-B", ROOT/"install.py", *args], cwd=repo,
                               text=True, capture_output=True, input=data, timeout=10,
                               env=dict(os.environ, HOME=str(home), CODEX_HOME=str(home/"custom")))
            self.assertEqual(p.returncode, 0, p.stderr)
            init, tools, result = [json.loads(line)["result"] for line in p.stdout.splitlines()]
            self.assertEqual({t["name"] for t in tools["tools"]}, {"send","resume","list"})
            self.assertFalse(result.get("isError"))
            self.assertEqual(list(home.iterdir()), [repo])
            return init["serverInfo"]["version"]
