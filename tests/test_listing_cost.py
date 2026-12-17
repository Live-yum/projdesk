"""Structural performance guardrails, not wall-clock targets."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from promaga import catalog, listing
from promaga.server import Service


class ListingCostTests(unittest.TestCase):
    def test_first_view_does_not_read_large_project_payloads(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite3"
            catalog.initialize(path)
            server = Service(path)
            for i in range(27):
                server.request("POST", "/api/projects", {
                    "name": f"交付项目 {i}", "code": f"LIST-{i:03d}",
                    "status": "active", "notes": "始终只应在详情中加载 " * 160,
                    "items": [{"type":"service", "name":f"调试与培训 {j}"} for j in range(30)],
                })
            with catalog.connect(path) as db:
                def no_heavy_metadata(action, table, column, *_):
                    if action == sqlite3.SQLITE_READ and (table, column) in {
                        ("projects", "data"), ("materials", "content"), ("outputs", "content"),
                    }:
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK
                db.set_authorizer(no_heavy_metadata)
                page = listing.projects(db, {"status": "active"})
                self.assertEqual((page["total"], page["page_size"], len(page["projects"])), (27, 20, 20))
                self.assertTrue(all("items" not in row and "notes" not in row for row in page["projects"]))
                later = listing.projects(db, {"status": "active", "page": "2"})
                self.assertEqual(len(later["projects"]), 7)
                self.assertTrue({r["id"] for r in page["projects"]}.isdisjoint(r["id"] for r in later["projects"]))
                project = page["projects"][0]["id"]
                self.assertEqual(listing.materials(db, project, {})["total"], 0)
                self.assertEqual(listing.outputs(db, project, {})["total"], 0)


if __name__ == "__main__":
    unittest.main()
