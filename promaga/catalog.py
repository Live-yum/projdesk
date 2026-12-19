"""SQLite metadata and immutable document snapshots in one local database."""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

MAX_UPLOAD = 12 << 20
MAX_SIGNATURE = 2 << 20
KEY = re.compile(r"[\w.\-]{1,64}\Z")
BASE_FIELDS = ("name", "code", "status", "party_a", "party_b", "customer", "order_no", "date", "amount", "notes")
STARTUP_FIELDS = ("direction", "contract_no", "order_amount", "tax_rate")
DIRECTIONS = {"party_a": "对甲方", "party_b": "对乙方"}
ITEM_FIELDS = ("type", "name", "spec", "quantity", "unit", "unit_price", "notes")
ITEM_FINANCIAL_FIELDS = ("line_amount", "tax_rate")
ITEM_SOURCE = re.compile(
    r"(equipment|service|items)\.([1-9]|[1-9][0-9]|1[0-9]{2}|200)\."
    r"(name|spec|quantity|unit|unit_price|notes|line_amount|tax_rate)"
)
STARTUP_LABELS = {
    "party_a": "甲方名称", "party_b": "乙方名称", "contract_no": "合同号",
    "order_no": "订单号", "order_amount": "订单金额", "tax_rate": "订单税率",
}
STATUS = {"planning": "筹备", "active": "进行中", "done": "已完成", "on_hold": "暂停"}
ALIASES = {
    "项目名称": "name", "项目编号": "code", "项目状态": "status", "甲方": "party_a", "乙方": "party_b",
    "甲方名称": "party_a", "乙方名称": "party_b",
    "客户": "customer", "订单号": "order_no", "项目日期": "date", "日期": "date", "金额": "amount",
    "项目金额": "amount", "备注": "notes", "项目方向": "direction",
    "合同号": "contract_no", "合同编号": "contract_no", "订单金额": "order_amount",
    "订单税率": "tax_rate", "税率": "tax_rate", "设备明细": "equipment_summary", "服务明细": "service_summary",
    "项目明细": "items_summary", "设备总额": "equipment_total", "服务总额": "service_total",
    "明细总额": "items_total", "设备项数": "equipment_count", "服务项数": "service_count"
}
INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
ID = re.compile(r"[a-f0-9]{32}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, data TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS materials(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
    category TEXT NOT NULL, party TEXT NOT NULL, size INTEGER NOT NULL, content BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS material_project ON materials(project_id,created_at DESC);
CREATE TABLE IF NOT EXISTS templates(
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, content BLOB NOT NULL,
    markers TEXT NOT NULL, bindings TEXT NOT NULL, revision INTEGER NOT NULL, sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outputs(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), template_id TEXT NOT NULL REFERENCES templates(id),
    template_name TEXT NOT NULL, template_revision INTEGER NOT NULL, name TEXT NOT NULL,
    kind TEXT NOT NULL, size INTEGER NOT NULL, content BLOB NOT NULL, sha256 TEXT NOT NULL, receipt TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS output_project ON outputs(project_id,created_at DESC);
"""

def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

def new_id():
    return uuid4().hex

def dump(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def text(raw, label, limit=240, required=False, strip=True):
    if not isinstance(raw, str) or len(raw) > limit or INVALID.search(raw):
        raise ValueError(f"{label}必须是有效文字，最多 {limit} 个字符。")
    value = raw.strip() if strip else raw
    if required and not value:
        raise ValueError(f"请填写{label}。")
    return value

def filename(raw):
    result = text(raw, "文件名", 160, True)
    if re.search(r'[\\/:*?"<>|\r\n\t]', result) or result.strip(". ") == "" or result.endswith((".", " ")):
        raise ValueError("文件名不适用于跨平台下载，请去掉特殊符号。")
    return result

def decode(raw, limit):
    if not isinstance(raw, str) or not raw or len(raw) > ((limit + 2)//3)*4:
        raise ValueError(f"文件不能为空，且不得超过 {limit // (1 << 20)} MiB。")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("文件编码无效，请重新选择文件。") from exc
    if not data or len(data) > limit:
        raise ValueError(f"文件不能为空，且不得超过 {limit // (1 << 20)} MiB。")
    return data

def as_dict(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}应为对象。")
    return value

def decimal(raw, label, places=2):
    s = text(raw, label, 28)
    if not s:
        return ""
    if not re.fullmatch(rf"[+-]?\d{{1,12}}(?:\.\d{{1,{places}}})?", s, flags=re.ASCII):
        raise ValueError(f"{label}须为数字（整数最多 12 位，小数最多 {places} 位）。")
    try:
        return format(Decimal(s), "f")
    except InvalidOperation as exc:
        raise ValueError(f"{label}无效。") from exc

def bounded_decimal(raw, label, places=2, upper=None):
    value = decimal(raw, label, places)
    if value:
        number = Decimal(value)
        if number < 0:
            raise ValueError(f"{label}不能为负数。")
        if upper is not None and number > upper:
            raise ValueError(f"{label}须在 0 至 {upper} 之间。")
    return value

def project_code():
    return "PRJ-" + new_id()[:12].upper()

def project_from_input(obj, *, existing=None, creating=False):
    as_dict(obj, "项目")
    existing = existing or {}
    # A blank direction is valid only for historical projects. The browser
    # explicitly submits a direction key when opening a new project.
    direction = text(obj.get("direction", existing.get("direction", "")), "项目方向", 16)
    startup = bool(direction or existing.get("direction") or creating and "direction" in obj)
    if startup and direction not in DIRECTIONS:
        raise ValueError("请选择对甲方或对乙方。")
    value = {}
    for key in BASE_FIELDS:
        source = obj.get(key, existing.get(key, ""))
        label = STARTUP_LABELS.get(key, {"name": "项目名称", "code": "项目编号"}.get(key, "项目字段"))
        value[key] = text(source, label, 3000 if key == "notes" else 160,
                          key == "name" or key == "code" and not (creating and startup),
                          strip=key != "notes")
    if not value["code"]:
        value["code"] = project_code()
    value["direction"] = direction
    value["contract_no"] = text(obj.get("contract_no", existing.get("contract_no", "")), "合同号", 160)
    value["order_amount"] = bounded_decimal(obj.get("order_amount", existing.get("order_amount", "")), "订单金额")
    value["tax_rate"] = bounded_decimal(obj.get("tax_rate", existing.get("tax_rate", "")), "订单税率", 4, 100)
    if startup:
        for key, label in STARTUP_LABELS.items():
            if not value[key]:
                raise ValueError(f"请填写{label}。")
    value["status"] = value["status"] or "planning"
    if value["status"] not in STATUS:
        raise ValueError("请选择有效的项目状态。")
    if value["date"]:
        try:
            if date.fromisoformat(value["date"]).isoformat() != value["date"]:
                raise ValueError
        except ValueError as exc:
            raise ValueError("项目日期须为 YYYY-MM-DD。") from exc
    value["amount"] = decimal(value["amount"], "项目金额")
    fields = as_dict(obj.get("fields", existing.get("fields", {})), "自定义字段")
    if len(fields) > 80 or any(not KEY.fullmatch(k) for k in fields):
        raise ValueError("自定义字段最多 80 项，名称只接受文字、数字、点、下划线或短横线。")
    value["fields"] = {k: text(v, f"自定义字段 {k}", 2000, strip=False) for k, v in fields.items()}
    items = obj.get("items", existing.get("items", []))
    if not isinstance(items, list) or len(items) > 200:
        raise ValueError("单项目最多 200 项设备及服务。")
    value["items"] = []
    for item in items:
        item = as_dict(item, "项目明细")
        it = {k: text(item.get(k, ""), "明细名称" if k == "name" else "明细字段",
                      120 if k == "name" else 300, k in ("type", "name"))
              for k in ITEM_FIELDS}
        if it["type"] not in ("equipment", "service"):
            raise ValueError("明细类型必须是设备或服务。")
        it["quantity"] = decimal(it["quantity"], "数量", 4)
        if it["quantity"] and Decimal(it["quantity"]) < 0:
            raise ValueError("数量不能为负数。")
        it["unit_price"] = decimal(it["unit_price"], "单价")
        it["line_amount"] = bounded_decimal(item.get("line_amount", ""), "明细金额")
        it["tax_rate"] = bounded_decimal(item.get("tax_rate", ""), "明细税率", 4, 100)
        if "image_id" in item:
            image_id = item["image_id"]
            if not isinstance(image_id, str) or image_id and not ID.fullmatch(image_id):
                raise ValueError("设备图片编号无效。")
            it["image_id"] = image_id
        value["items"].append(it)
    return value

def field_source(key):
    return bool(isinstance(key, str) and (
        key in BASE_FIELDS or key in STARTUP_FIELDS
        or re.fullmatch(r"(equipment|service|items)_(count|total|summary)", key)
        or key.startswith("fields.") and KEY.fullmatch(key[7:])
        or ITEM_SOURCE.fullmatch(key)
    ))

def _items(project, which):
    return [i for i in project["items"] if which == "items" or which == i["type"]]

def _money_number(v):
    # Excel has a finite numeric precision; preserve unusually large aggregated
    # values as decimal text instead of silently rounding significant digits.
    return float(v) if len(v.as_tuple().digits) <= 15 else format(v, "f")

def resolve_field(project, source, for_excel=True):
    if source == "status":
        return STATUS[project["status"]]
    if source == "direction":
        return DIRECTIONS.get(project.get(source), "")
    if source in BASE_FIELDS or source in STARTUP_FIELDS:
        v = project.get(source, "")
        return _money_number(Decimal(v)) if for_excel and source in {"amount", "order_amount", "tax_rate"} and v else v
    if source.startswith("fields."):
        key = source[7:]
        if key not in project["fields"]:
            raise ValueError(f"当前项目没有自定义字段「{key}」；可以添加此字段或改为手写留白。")
        return project["fields"][key]
    if "." in source:
        which, row, field = source.split(".")
        items = _items(project, which)
        if int(row) > len(items):
            return ""
        value = items[int(row)-1].get(field, "")
        numeric = field in {"quantity", "unit_price", "line_amount", "tax_rate"}
        return _money_number(Decimal(value)) if for_excel and numeric and value else value
    which, how = source.split("_")
    items = _items(project, which)
    if how == "count":
        return len(items)
    if how == "total":
        total = sum((Decimal(i["quantity"] or "0") * Decimal(i["unit_price"] or "0")
                     for i in items), Decimal("0.00"))
        return _money_number(total) if for_excel else format(total, "f")
    return "\n".join(i["name"] + (f" × {i['quantity']}" if i["quantity"] else "") +
                     (f" {i['unit'][:16]}" if i["unit"] else "") for i in items)

@contextmanager
def connect(path):
    from .listing import fold
    db = sqlite3.connect(path, timeout=8.0)
    db.row_factory = sqlite3.Row
    db.create_function("promaga_fold", 1, fold, deterministic=True)
    db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

def initialize(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    from . import device_images, listing, tasks
    with connect(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 2:
            raise RuntimeError("此数据库来自更高版本的 Promaga。")
        if version < 2:
            # executescript() commits a pending transaction before executing;
            # keep schema, backfill, and version change in the same transaction.
            for statement in (SCHEMA + listing.SCHEMA + tasks.SCHEMA).split(";"):
                if statement.strip():
                    db.execute(statement)
            listing.backfill(db)
            db.execute("PRAGMA user_version=2")
        device_images.initialize(db)

def project_view(row):
    out = json.loads(row["data"])
    for key in STARTUP_FIELDS:
        out.setdefault(key, "")
    for item in out.get("items", []):
        for key in ITEM_FINANCIAL_FIELDS:
            item.setdefault(key, "")
    return out | {k: row[k] for k in ("id", "created_at", "updated_at")}

def material_view(row):
    return {k: row[k] for k in ("id", "name", "category", "party", "size", "created_at")}

def output_view(row):
    return {k: row[k] for k in ("id", "name", "kind", "template_name", "template_revision", "size", "sha256", "created_at")}

def template_view(row):
    return {k: row[k] for k in ("id", "name", "kind", "revision", "size", "sha256", "created_at", "updated_at")} | {
        k: json.loads(row[k]) for k in ("markers", "bindings")
    }
