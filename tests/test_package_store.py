import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from app.hafen.dlc_package import DlcFile, DlcPackage
from app.hafen.package_store import MAX_FILES, PackageStore


class PackageStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "packages.db"
        self.store = PackageStore(self.path)
        self.source = "https://example.org/shared.bin"

    def import_groups(self):
        return self.store.import_container("Collection.dlc", [
            DlcPackage("Teil", [DlcFile(self.source, "Kopie A", 50)]),
            DlcPackage("Teil", [DlcFile(self.source, "Kopie B"), DlcFile(self.source + "?part=3", "C", 100)]),
        ])

    def test_import_keeps_package_order_and_duplicate_membership_after_restart(self):
        result = self.import_groups()
        reopened = PackageStore(self.path)
        groups = reopened.summaries(result.container_id)
        self.assertEqual([(g.name, g.count) for g in groups], [("Teil", 1), ("Teil", 2)])
        self.assertNotEqual(groups[0].key, groups[1].key)
        entries = reopened.actionable("container", result.container_id)
        self.assertEqual(entries, result.entries)
        self.assertNotEqual(entries[0].entry_id, entries[1].entry_id)
        top, = reopened.summaries()
        self.assertEqual((top.known, top.total, top.count, top.ready), (2, 150, 3, 3))

    def test_shared_transfer_updates_duplicate_entries_and_ignores_duplicate_snapshots(self):
        result = self.import_groups()
        for entry in result.entries[:2]:
            self.store.bind_task(entry.entry_id, "task")
        snapshot = {"task_id": "task", "status": "running", "total": 100, "received": 27}
        self.store.update_tasks([snapshot])
        revision = self.store.revision()
        top, = self.store.summaries()
        self.assertEqual((top.running, top.received, top.total, top.ready), (2, 54, 300, 1))
        self.store.update_tasks([snapshot])
        self.assertEqual(self.store.revision(), revision)
        self.store.update_tasks([dict(snapshot, status="completed")], removed_ids=["task"])
        top, = self.store.summaries()
        self.assertEqual((top.finished, top.received, top.ready), (2, 200, 1))

    def test_prepare_retry_rejects_stale_task_and_recovers_confirmed_transfer(self):
        result = self.import_groups()
        first, second, third = result.entries
        old = time.time() - 3
        self.store.set_state([first.entry_id, second.entry_id], "prepared")
        self.assertFalse(self.store.recover_task(first.entry_id, "obsolete", old))
        self.assertTrue(self.store.recover_task(first.entry_id, "confirmed", time.time()))
        self.store.bind_task(third.entry_id, "missing")
        self.store.reconcile_tasks(["confirmed"])
        first_now, = self.store.files(first.package_id)
        self.assertEqual((first_now.status, first_now.task_id), ("waiting", "confirmed"))
        self.assertEqual([e.status for e in self.store.files(second.package_id)], ["interrupted", "removed"])
        self.assertEqual([e.entry_id for e in self.store.actionable("container", result.container_id)],
                         [second.entry_id, third.entry_id])

    def test_filter_returns_failed_files_with_error_and_preserves_group_totals(self):
        result = self.import_groups()
        first, second, third = result.entries
        self.store.set_state([first.entry_id], "handed_off")
        self.store.set_state([third.entry_id], "failed", "Konto: Tageslimit erreicht.")
        group, = self.store.summaries(result.container_id, failed_only=True)
        self.assertEqual((group.key, group.count, group.failed), (second.package_id, 2, 1))
        entry, = self.store.actionable("container", result.container_id, failed_only=True)
        self.assertEqual((entry.entry_id, entry.error), (third.entry_id, "Konto: Tageslimit erreicht."))
        self.assertEqual([entry], self.store.files(second.package_id, failed_only=True))

    def test_oversize_import_is_atomic_and_explains_limit(self):
        file = DlcFile(self.source, "Datei")
        with self.assertRaisesRegex(ValueError, "10.000"):
            self.store.import_container("Zu groß", [DlcPackage("Paket", [file] * (MAX_FILES + 1))])
        self.assertEqual(self.store.summaries(), [])
        self.assertEqual(self.store.revision(), 0)

    def test_imports_on_separate_threads_use_independent_connections(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(self.import_groups) for _ in range(2)]
            containers = [future.result().container_id for future in results]
        self.assertEqual({s.key for s in self.store.summaries()}, set(containers))
        self.assertEqual(self.store.revision(), 2)
