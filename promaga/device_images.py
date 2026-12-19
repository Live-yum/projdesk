"""Project-scoped, bounded PNG device photographs, separate from project JSON."""
from __future__ import annotations

import json
import struct

from . import catalog, formats

MAX_BYTES = 2 << 20
MAX_SIDE = 1600
MAX_PIXELS = 2_000_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS device_images(
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    content BLOB NOT NULL
)
"""


def initialize(db):
    # Additive for existing v2 databases (older databases still complete their
    # original migration first). Keep this inside catalog.initialize's txn.
    db.execute(SCHEMA)
    db.execute("CREATE INDEX IF NOT EXISTS device_images_project ON device_images(project_id)")


def restrict_create(payload):
    for item in payload.get("items", []):
        if "image_data" in item or item.get("image_id"):
            raise ValueError("请先创建项目，再在设备明细中添加图片。")


def _decode(raw):
    data = catalog.decode(raw, MAX_BYTES)
    if len(data) < 33 or not data.startswith(formats.PNG_SIGNATURE) or data[8:16] != b"\0\0\0\rIHDR":
        raise ValueError("设备图片须为可读取的静态 PNG。")
    width, height = struct.unpack_from(">II", data, 16)
    if not (1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError("设备图片最长边不得超过 1,600 像素，总像素不得超过 200 万。")
    try:
        clean = formats.read_signature(data)["data"]
    except ValueError as exc:
        raise ValueError("无法读取设备图片，请重新选择普通静态 PNG 或 JPEG。") from exc
    if len(clean) > MAX_BYTES:
        raise ValueError("设备图片不得超过 2 MiB。")
    return clean


def prepare(db, project_id, submitted, normalized):
    """Validate metadata and prepare changes inside the project write transaction."""
    previous = {row["id"] for row in db.execute("SELECT id FROM device_images WHERE project_id=?", (project_id,))}
    added, retained = {}, set()
    for raw, item in zip(submitted, normalized, strict=True):
        path = raw.get("image_id", "")
        if not isinstance(path, str) or path and not catalog.ID.fullmatch(path):
            raise ValueError("设备图片编号无效。")
        has_upload = "image_data" in raw
        if (path or has_upload) and item["type"] != "equipment":
            raise ValueError("仅设备明细可以添加图片。")
        if path and path not in previous:
            raise ValueError("找不到本项目中的设备图片，请重新读取项目。")
        if has_upload:
            data = _decode(raw["image_data"])
            path = catalog.new_id()
            added[path] = data
        if path:
            if path in retained:
                raise ValueError("每张设备图片只能关联当前项目中的一条明细。")
            item["image_id"] = path
            retained.add(path)
        elif "image_id" in raw:
            item["image_id"] = ""
    return added, previous - retained


def store(db, project_id, changes):
    added, removed = changes
    db.executemany("INSERT INTO device_images(id,project_id,content) VALUES(?,?,?)",
                   ((image_id, project_id, data) for image_id, data in added.items()))
    db.executemany("DELETE FROM device_images WHERE project_id=? AND id=?",
                   ((project_id, image_id) for image_id in removed))


def read(db, project_id, image_id):
    row = db.execute("""SELECT d.content, p.data FROM device_images AS d
                       JOIN projects AS p ON p.id=d.project_id
                       WHERE d.project_id=? AND d.id=?""", (project_id, image_id)).fetchone()
    if row is None:
        return None
    items = json.loads(row["data"]).get("items", [])
    if any(item.get("type") == "equipment" and item.get("image_id") == image_id for item in items):
        return row["content"]
    return None
