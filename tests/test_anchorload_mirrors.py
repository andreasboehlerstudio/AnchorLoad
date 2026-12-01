import asyncio
import hashlib
import http.server
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from app.hafen.mirror_task import create_mirror_task, MirrorTask
from app.models.task import Task, TaskError, TaskStatus


class MirrorTransferTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = b"AnchorLoad mirror test\n" * 1000
        self.digest = hashlib.sha256(self.fixture).hexdigest()
        self.requests = []
        test = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(self.path)
                if self.path == "/missing":
                    self.send_error(404)
                    return
                if self.path == "/occupied":
                    test.target.write_bytes(b"other file")
                data = b"bad data" if self.path == "/corrupt" else test.fixture
                self.send_response(200)
                self.send_header("Content-Length", str(len(data) + (100 if self.path == "/cut" else 0)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *_):
                pass
        self.temp = TemporaryDirectory()
        self.target = Path(self.temp.name) / "mirror.txt"
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1",0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    async def asyncTearDown(self):
        await asyncio.to_thread(self.server.shutdown)
        self.server.server_close()
        self.temp.cleanup()

    def task(self, *paths):
        return create_mirror_task([self.base+p for p in paths], self.digest.upper(), self.target)

    async def transfer(self, task):
        task.setStatus(TaskStatus.RUNNING)
        await task.run(lambda _count: None, lambda: asyncio.sleep(0))

    async def test_failover_persistence_and_verified_bytes(self):
        task = Task.fromDict(self.task("/missing","/cut","/corrupt","/valid").toDict())
        self.assertIsInstance(task, MirrorTask)
        await self.transfer(task)
        self.assertEqual(self.requests, ["/missing","/cut","/corrupt","/valid"])
        self.assertEqual(self.target.read_bytes(), self.fixture)
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        self.assertEqual(task.currentSnapshot()[2], len(self.fixture))
        self.assertEqual(task.checksums["sha256"], self.digest)
        restored = Task.fromDict(task.toDict())
        restored.deleteFiles()
        self.assertFalse(self.target.exists())

    async def test_all_invalid_never_publish_and_retry(self):
        task = self.task("/corrupt","/missing")
        with self.assertRaisesRegex(TaskError, "SHA-256"):
            await self.transfer(task)
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertEqual(list(self.target.parent.iterdir()), [])
        task.reset()
        task.steps[0].sources.append(self.base+"/valid")
        await self.transfer(task)
        self.assertEqual(self.target.read_bytes(), self.fixture)

    async def test_output_race_and_changed_original(self):
        task = self.task("/occupied","/valid")
        with self.assertRaises(TaskError):
            await self.transfer(task)
        task.deleteFiles()
        self.assertEqual(self.target.read_bytes(), b"other file")
        with self.assertRaises(ValueError):
            self.task("/occupied","/valid")
        self.target.unlink()
        task = self.task("/valid","/missing")
        await self.transfer(task)
        self.target.write_bytes(b"user changed it")
        task.deleteFiles()
        self.assertEqual(self.target.read_bytes(), b"user changed it")

    async def test_cancel_and_validation(self):
        task = self.task("/valid","/missing")
        async def cancel():
            raise asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await task.run(lambda _: None, cancel)
        self.assertEqual(list(self.target.parent.iterdir()), [])
        with self.assertRaises(ValueError):
            create_mirror_task([self.base+"/a",self.base+"/b"],"bad",self.target)
        with self.assertRaises(ValueError):
            self.task("/valid", "/valid")


if __name__ == "__main__":
    unittest.main()
