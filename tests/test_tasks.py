"""Exercise the project checklist against SQLite and synthetic records."""
import sqlite3
import unittest

from promaga import catalog, tasks


class ChecklistTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(catalog.SCHEMA)
        self.db.executescript(tasks.SCHEMA)
        self.db.executemany("INSERT INTO projects(id,code,data,created_at,updated_at) VALUES(?,?,'{}','','')",
                            [("a"*32, "a"), ("b"*32, "b")])
        self.db.commit()

    def call(self, method="GET", tail=(), data=None, query=None, project="a"*32):
        with self.db:
            return tasks.route(self.db, method, project, list(tail), data or {}, query or {})

    def add(self, title="核对验收单", due="", **extra):
        return self.call("POST", data={"title": title, "party": "party_b", "due_date": due, **extra})["task"]

    def update(self, row, **changes):
        data = {k: row[k] for k in ("title", "party", "due_date", "notes", "done")}
        return self.call("PUT", (row["id"],), data | {"expected_revision": row["revision"]} | changes)["task"]

    def test_complete_reopen_edit_and_delete_with_revision(self):
        task = self.add()
        self.assertEqual(task["notes"], "")
        self.assertFalse(task["done"])
        self.assertEqual(task["revision"], 1)
        done = self.update(task, done=True, notes="书面确认")
        self.assertTrue(done["done"])
        with self.assertRaises(tasks.TaskError) as stale:
            self.update(task, title="不会覆盖")
        self.assertEqual(stale.exception.status, 409)
        reopened = self.update(done, done=False, title="补齐签收记录")
        self.assertEqual((reopened["revision"], reopened["done"], reopened["title"]), (3, False, "补齐签收记录"))
        self.assertEqual(reopened["created_at"], task["created_at"])
        with self.assertRaises(tasks.TaskError) as stale_remove:
            self.call("POST", (task["id"], "remove"), {"expected_revision": 2})
        self.assertEqual(stale_remove.exception.status, 409)
        self.assertEqual(self.call("POST", (task["id"], "remove"), {"expected_revision": 3}), {"ok": True})
        self.assertEqual(self.call()["tasks"], [])

    def test_overdue_and_local_calendar_week_boundaries(self):
        self.add("昨天", "2026-02-26")
        self.add("今天", "2026-02-27")
        self.add("第七天", "2026-03-05")
        self.add("第八天", "2026-03-06")
        self.add("未设截止")
        self.add("已完成", "2026-02-10", done=True)
        self.add("完成且在本周", "2026-03-01", done=True)

        def titles(state):
            return [row["title"] for row in self.call(query={"state": state, "today": "2026-02-27"})["tasks"]]

        self.assertEqual(titles("overdue"), ["昨天"])
        self.assertEqual(titles("week"), ["今天", "第七天"])
        self.assertEqual(titles("open"), ["昨天", "今天", "第七天", "第八天", "未设截止"])
        self.assertEqual(titles("done"), ["已完成", "完成且在本周"])
        with self.assertRaises(tasks.TaskError) as invalid:
            self.call(query={"state": "week", "today": "2026-02-30"})
        self.assertEqual(invalid.exception.status, 400)

    def test_search_and_slicing_are_literal_and_scope_safe(self):
        task = self.add("ＤＯＣ　验收_%", notes="约甲方现场")
        self.add("DOC 另一个")
        self.add("无关")
        got = self.call(query={"q": "doc　_%　约甲方"})
        self.assertEqual([row["id"] for row in got["tasks"]], [task["id"]])
        filtered = self.call(query={"q": "doc", "page_size": "1", "page": "2"})
        self.assertEqual((filtered["total"], filtered["page"], filtered["page_size"], len(filtered["tasks"])), (2, 2, 1, 1))
        self.assertEqual(self.call(query={"page_size": "1000"})["page_size"], 100)
        self.assertEqual(self.call(project="b"*32)["tasks"], [])
        with self.assertRaises(tasks.TaskError) as wrong_project:
            self.call("POST", (task["id"], "remove"), {"expected_revision": 1}, project="b"*32)
        self.assertEqual(wrong_project.exception.status, 404)
        self.assertEqual(self.call(query={"q": "doc"})["total"], 2)
        with self.assertRaises(tasks.TaskError) as missing_project:
            self.call(project="c"*32)
        self.assertEqual(missing_project.exception.status, 404)

    def test_validate_new_input_and_required_revision(self):
        for changes in ({"title": "  "}, {"party": "unknown"}, {"due_date": "2026-02-30"}, {"done": "true"}):
            with self.subTest(changes=changes), self.assertRaises(tasks.TaskError) as bad:
                self.call("POST", data={"title": "验收", "party": "internal"} | changes)
            self.assertEqual(bad.exception.status, 400)
        task = self.add()
        for change in ({}, {"expected_revision": True}):
            with self.assertRaises(tasks.TaskError) as bad:
                self.call("POST", (task["id"], "remove"), change)
            self.assertEqual(bad.exception.status, 400)
