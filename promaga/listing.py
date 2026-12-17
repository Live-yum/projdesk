"""SQLite-backed, bounded searches used by the workbench and its sidebars."""
from __future__ import annotations

import json
import re
import unicodedata

from . import catalog as c

DEFAULT_PAGE = 20
MAX_QUERY = 120
MAX_TERMS = 10
PROJECT_SEARCH_FIELDS = ("code", "name", "party_a", "party_b", "customer", "order_no")
PROJECT_PUBLIC_FIELDS = tuple(x for x in c.BASE_FIELDS if x != "notes")
OUTPUT_COLUMNS = "id,name,kind,template_name,template_revision,size,sha256,created_at"
MATERIAL_COLUMNS = "id,name,category,party,size,created_at"
SCHEMA = """
CREATE TABLE IF NOT EXISTS project_catalog(
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    status TEXT NOT NULL, search_text TEXT NOT NULL, summary TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS catalog_latest ON project_catalog(updated_at DESC, project_id DESC);
CREATE INDEX IF NOT EXISTS catalog_status_latest ON project_catalog(status, updated_at DESC, project_id DESC);
CREATE INDEX IF NOT EXISTS material_latest ON materials(project_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS material_party_latest ON materials(project_id,party,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS output_latest ON outputs(project_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS output_kind_latest ON outputs(project_id,kind,created_at DESC,id DESC);
DROP INDEX IF EXISTS material_project;
DROP INDEX IF EXISTS output_project;
"""

def fold(text):
    """Unicode literal matching, without SQL LIKE wildcards."""
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())

def update_project(db, pid, project, created_at, updated_at):
    summary = {k: project.get(k, "") for k in PROJECT_PUBLIC_FIELDS}
    summary.update(id=pid, created_at=created_at, updated_at=updated_at)
    needle = "\n".join(fold(project.get(k, "")) for k in PROJECT_SEARCH_FIELDS)
    db.execute(
        """INSERT INTO project_catalog(project_id,status,search_text,summary,updated_at)
           VALUES(?,?,?,?,?)
           ON CONFLICT(project_id) DO UPDATE SET status=excluded.status,
           search_text=excluded.search_text,summary=excluded.summary,updated_at=excluded.updated_at""",
        (pid, project["status"], needle, c.dump(summary), updated_at),
    )

def backfill(db):
    # Do not materialize a whole v1 database of equipment lists in memory.
    for row in db.execute("SELECT id,data,created_at,updated_at FROM projects ORDER BY id"):
        update_project(db,row["id"],json.loads(row["data"]),row["created_at"],row["updated_at"])

def _page_number(query, name, default, maximum):
    text = query.get(name, str(default))
    if not re.fullmatch(r"[0-9]{1,7}", text) or not 1 <= int(text) <= maximum:
        raise ValueError(f"{name} 必须是 1 至 {maximum} 的整数。")
    return int(text)

def query_terms(query):
    terms = fold(c.text(query.get("q", ""), "搜索词", MAX_QUERY)).split()
    if len(terms) > MAX_TERMS:
        raise ValueError(f"最多允许 {MAX_TERMS} 个搜索词。")
    return list(dict.fromkeys(terms))

def _filter(query, key, choices):
    v = query.get(key, "")
    if not v:
        return None
    if v not in choices:
        raise ValueError("列表筛选条件无效。")
    return v

def _where(conditions):
    return " WHERE " + " AND ".join(conditions) if conditions else ""

def _filter_text(conditions, args, expression, query):
    for term in query_terms(query):
        conditions.append(f"instr({expression},?)>0")
        args.append(term)

def _page(db, query, table, columns, conditions, args, order, result_key, serialize):
    n = _page_number(query,"page",1,1_000_000)
    size = _page_number(query,"page_size",DEFAULT_PAGE,100)
    where = _where(conditions)
    # One SQLite snapshot when both COUNT and page are queried, giving an
    # unambiguous last page even when another tab deletes the previous last row.
    if not db.in_transaction:
        db.execute("BEGIN")
    total = db.execute(f"SELECT COUNT(*) FROM {table}{where}", args).fetchone()[0]
    n = min(n, max(1, (total + size - 1)//size))
    rows = db.execute(f"SELECT {columns} FROM {table}{where} ORDER BY {order} LIMIT ? OFFSET ?",
                      [*args,size,(n-1)*size])
    return {result_key:[serialize(r) for r in rows], "total":total, "page":n, "page_size":size}

def projects(db, query):
    conditions, args = [], []
    status = _filter(query,"status",c.STATUS)
    if status:
        conditions.append("status=?")
        args.append(status)
    _filter_text(conditions,args,"search_text",query)
    return _page(db,query,"project_catalog","summary",conditions,args,
                 "updated_at DESC,project_id DESC","projects",lambda row:json.loads(row["summary"]))

def materials(db, pid, query):
    conditions, args = ["project_id=?"], [pid]
    party = _filter(query,"party",("party_a","party_b","internal"))
    if party:
        conditions.append("party=?")
        args.append(party)
    _filter_text(conditions,args,"promaga_fold(name || ' ' || category)",query)
    return _page(db,query,"materials",MATERIAL_COLUMNS,conditions,args,
                 "created_at DESC,id DESC","materials",c.material_view)

def outputs(db, pid, query):
    conditions, args = ["project_id=?"], [pid]
    kind = _filter(query,"kind",("docx","xlsx"))
    if kind:
        conditions.append("kind=?")
        args.append(kind)
    _filter_text(conditions,args,"promaga_fold(name || ' ' || template_name)",query)
    return _page(db,query,"outputs",OUTPUT_COLUMNS,conditions,args,
                 "created_at DESC,id DESC","outputs",c.output_view)
