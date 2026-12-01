import asyncio
import re
import struct
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features"))
from app.config.cfg import cfg
from app.hafen.host_rules import HostRules
from app.hafen.renewal import parse_provider_task
from app.models.task import Task, TaskError, TaskOptions, TaskStatus
from app.services.task_service import TaskQueue


class LeaseServer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/first" and self.server.expired:
            self.send_response(403)
            self.end_headers()
            return
        data = self.server.body
        tag = self.server.firstTag if self.path == "/first" else self.server.secondTag
        requested = self.headers.get("Range", "")
        self.server.requests.append((self.path, requested, self.headers.get("If-Match")))
        partial = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
        if partial:
            start = int(partial[1])
            end = int(partial[2]) if partial[2] else len(data) - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            data = data[start:end + 1]
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", 'attachment; filename="archive.bin"')
        self.send_header("Content-Length", str(len(data)))
        if tag:
            self.send_header("ETag", tag)
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass


class RenewalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), LeaseServer)
        self.server.expired = False
        self.server.firstTag = self.server.secondTag = '"v1"'
        self.server.body = bytes(range(251)) * 20
        self.server.requests = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        old_proxy = cfg.proxyServer.value
        cfg.set(cfg.proxyServer, "Off", save=False)
        self.addCleanup(cfg.set, cfg.proxyServer, old_proxy, False)

    async def lost_lease(self, tag):
        options = TaskOptions(url="https://example.org/stable", providerName="LinkSnappy",
                              transferUrl=self.base + "/first", headers={}, clientProfile="raw",
                              outputFolder=Path(self.temp.name), subworkerCount=1)
        task = Task.fromDict((await parse_provider_task(options)).toDict())
        self.assertEqual((task.url, task.providerName), (options.url, options.providerName))
        self.assertEqual(task.steps[0].entityTag, '"v1"')
        self.server.expired = True
        self.server.secondTag = tag
        Path(task.outputPath).write_bytes(self.server.body[:120] + b"\x00" * (len(self.server.body) - 120))
        task.steps[0].recordPath.write_bytes(struct.pack("<QQQ", 0, 120, len(self.server.body) - 1))
        task.setStatus(TaskStatus.RUNNING)
        return task

    async def test_expired_transfer_resumes_matching_content_from_checkpoint(self):
        task = await self.lost_lease('"v1"')
        with patch("http_pack.task.resolve_saved", return_value=self.base + "/second") as account:
            await asyncio.wait_for(task.run(lambda n: None, lambda: asyncio.sleep(0)), 12)
        account.assert_called_once_with("LinkSnappy", task.url)
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        self.assertEqual(Path(task.outputPath).read_bytes(), self.server.body)
        self.assertIn(("/second", f"bytes=120-{len(self.server.body)-1}", '"v1"'), self.server.requests)
        self.assertFalse(task.steps[0].recordPath.exists())

    async def test_replacement_same_length_different_etag_keeps_partial(self):
        task = await self.lost_lease('"v2"')
        expected = Path(task.outputPath).read_bytes()
        with patch("http_pack.task.resolve_saved", return_value=self.base + "/second"):
            with self.assertRaisesRegex(TaskError, "Identität"):
                await asyncio.wait_for(task.run(lambda n: None, lambda: asyncio.sleep(0)), 12)
        self.assertEqual(Path(task.outputPath).read_bytes(), expected)
        self.assertTrue(task.steps[0].recordPath.exists())
        self.assertEqual(task.status, TaskStatus.FAILED)


class HostRuleTests(unittest.TestCase):
    def test_schedule_handles_midnight_and_half_open_boundaries(self):
        rules = HostRules(window=True, start=22*60, end=4*60)
        self.assertTrue(rules.is_open(22*60))
        self.assertTrue(rules.is_open(3*60+59))
        self.assertFalse(rules.is_open(4*60))
        self.assertFalse(rules.is_open(14*60))
        self.assertTrue(HostRules(window=True, start=4, end=4).is_open(300))

    def test_host_rules_group_subdomains_and_select_eligible_tasks_in_order(self):
        rules = HostRules.load({"overrides": {"example.org": 1}})
        self.assertEqual(rules.host("https://a.example.org/1"), rules.host("https://b.example.org/2"))
        self.assertNotEqual(rules.host("https://notexample.org/f"), "example.org")
        queue = TaskQueue()
        for key in ["a", "b", "c"]:
            queue.wait(key)
        self.assertEqual(queue.nextWaiting(lambda key: key == "b"), "b")
        self.assertEqual(queue.waitingOrder(), ["a", "c"])
