"""Small offline task list scoped to one project."""
from datetime import date
import re
import unicodedata

from . import catalog

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    title TEXT NOT NULL, party TEXT NOT NULL CHECK(party IN ('party_a', 'party_b', 'internal')),
    due_date TEXT NOT NULL, notes TEXT NOT NULL,
    done INTEGER NOT NULL CHECK(done IN (0, 1)), revision INTEGER NOT NULL CHECK(revision > 0),
    search_key TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_project_order ON tasks(
    project_id, done, (due_date = ''), due_date, created_at DESC, id DESC
);
CREATE INDEX IF NOT EXISTS tasks_project_due ON tasks(project_id, done, due_date);
"""
FIELDS = "id,title,party,due_date,notes,done,revision,created_at,updated_at"
PARTIES = {"party_a": "甲方", "party_b": "乙方", "internal": "内部"}


class TaskError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _text(value, label, size, required=False):
    try:
        return catalog.text(value, label, size, required=required)
    except ValueError as exc:
        raise TaskError(400, str(exc)) from exc


def _date(value, label, optional=False):
    if optional and value == "":
        return ""
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError as exc:
        raise TaskError(400, f"{label}须为有效的 YYYY-MM-DD 日期。") from exc


def _fold(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _page(query, key, default, max_value):
    value = query.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}", value) or int(value) == 0:
        raise TaskError(400, "分页参数须为正整数。")
    return min(int(value), max_value)


def _view(row):
    item = dict(row)
    item["done"] = bool(item["done"])
    return item


def _list(db, project_id, query):
    page = _page(query, "page", 1, 999999999)
    size = _page(query, "page_size", 20, 100)
    state = query.get("state", "all")
    if state not in {"all", "open", "done", "overdue", "week"}:
        raise TaskError(400, "请选择有效的待办筛选范围。")
    today = _date(query["today"], "今日日期") if "today" in query else date.today()
    terms = _fold(_text(query.get("q", ""), "搜索词", 120)).split()
    clauses = ["project_id=?"]
    args = [project_id]
    if state != "all":
        clauses.append("done=?")
        args.append(int(state == "done"))
    if state == "overdue":
        clauses.append("due_date<>'' AND due_date<?")
        args.append(today.isoformat())
    elif state == "week":
        upper = date.fromordinal(min(today.toordinal() + 6, date.max.toordinal()))
        clauses.append("due_date BETWEEN ? AND ?")
        args.extend((today.isoformat(), upper.isoformat()))
    for term in terms:
        clauses.append("instr(search_key,?)>0")
        args.append(term)
    where = " AND ".join(clauses)
    if not db.in_transaction:
        db.execute("BEGIN")
    total = db.execute(f"SELECT count(*) FROM tasks WHERE {where}", args).fetchone()[0]
    page = min(page, max(1, (total + size - 1) // size))
    rows = db.execute(
        f"SELECT {FIELDS} FROM tasks WHERE {where} "
        "ORDER BY done,(due_date = ''),due_date,created_at DESC,id DESC LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    return {"tasks": [_view(row) for row in rows], "total": total, "page": page, "page_size": size}


def _payload(payload):
    title = _text(payload.get("title"), "待办名称", 160, required=True)
    party = payload.get("party")
    if not isinstance(party, str) or party not in PARTIES:
        raise TaskError(400, "请选择有效的待办归属。")
    due = _date(payload.get("due_date", ""), "截止日期", optional=True)
    notes = _text(payload.get("notes", ""), "待办备注", 2000)
    done = payload.get("done", False)
    if not isinstance(done, bool):
        raise TaskError(400, "完成状态须为布尔值。")
    return title, party, due.isoformat() if due else "", notes, int(done), _fold(
        " ".join((title, PARTIES[party], notes)),
    )


def _revision(payload):
    rev = payload.get("expected_revision")
    if type(rev) is not int or not 0 < rev < 2**63 - 1:
        raise TaskError(400, "缺少有效的待办版本，请刷新页面。")
    return rev


def _task(db, project_id, task_id):
    row = db.execute(f"SELECT {FIELDS} FROM tasks WHERE project_id=? AND id=?", (project_id, task_id)).fetchone()
    if row is None:
        raise TaskError(404, "找不到待办。")
    return _view(row)


def _assert_changed(db, cursor, project_id, task_id):
    if cursor.rowcount == 0:
        _task(db, project_id, task_id)
        raise TaskError(409, "待办已在其他页面更新，请刷新后重试。")


def route(db, method, project_id, parts, payload, query):
    """Process a task endpoint using the caller's connection/transaction."""
    if db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
        raise TaskError(404, "找不到项目。")
    if not parts and method == "GET":
        return _list(db, project_id, query)
    if not parts and method == "POST":
        task_id, ts = catalog.new_id(), catalog.now()
        db.execute(
            "INSERT INTO tasks(id,project_id,title,party,due_date,notes,done,search_key,revision,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            (task_id, project_id, *_payload(payload), ts, ts),
        )
        return {"task": _task(db, project_id, task_id)}

    if not parts or not catalog.ID.fullmatch(parts[0]):
        raise TaskError(404, "找不到待办。")
    task_id = parts[0]
    if len(parts) == 1 and method == "PUT":
        rev = _revision(payload)
        cursor = db.execute(
            "UPDATE tasks SET title=?,party=?,due_date=?,notes=?,done=?,search_key=?,updated_at=?,revision=revision+1 "
            "WHERE project_id=? AND id=? AND revision=?",
            (*_payload(payload), catalog.now(), project_id, task_id, rev),
        )
        _assert_changed(db, cursor, project_id, task_id)
        return {"task": _task(db, project_id, task_id)}
    if len(parts) == 2 and parts[1] == "remove" and method == "POST":
        cursor = db.execute(
            "DELETE FROM tasks WHERE project_id=? AND id=? AND revision=?",
            (project_id, task_id, _revision(payload)),
        )
        _assert_changed(db, cursor, project_id, task_id)
        return {"ok": True}
    raise TaskError(404, "找不到待办地址。")
