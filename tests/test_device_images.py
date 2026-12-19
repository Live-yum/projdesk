"""Device images are local scoped blobs, not project JSON or materials."""
from base64 import b64encode
from contextlib import contextmanager
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zlib

from promaga import catalog, formats
from promaga.server import HTTPServer, Service


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _photo(rgb, width=2, height=1):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = (b"\0" + bytes(rgb) * width) * height
    return formats.PNG_SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(pixels)) + _chunk(b"IEND", b"")


@contextmanager
def _service(db):
    http = HTTPServer(("127.0.0.1", 0), Service(db))
    thread = Thread(target=http.serve_forever, args=(.03,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        http.server_close()
        thread.join(1)


class DeviceImages(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.db = Path(root) / "fixture.sqlite3"
        catalog.initialize(self.db)
        self.url = self.enterContext(_service(self.db))
        self.case = {"name": "设备巡检", "code": "P-设备", "items": [{"type": "equipment", "name": "流量计"}]}
        self.a = self.ok("/api/projects", "POST", self.case)["project"]
        self.b = self.ok("/api/projects", "POST", self.case | {"code": "Q-设备"})["project"]
        self.route = "/api/projects/" + self.a["id"]

    def call(self, path, method="GET", body=None):
        headers = {"Content-Type": "application/json", "X-Promaga": "1"} if body is not None else {}
        raw = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = Request(self.url + path, data=raw, method=method, headers=headers)
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            content = response.read()
            if response.headers.get_content_type() == "application/json":
                content = json.loads(content)
            return response.status, content, response.headers

    def ok(self, path, method="GET", body=None):
        status, value, _ = self.call(path, method, body)
        self.assertEqual(status, 200, value)
        return value

    def attach(self, photo):
        encoded = b64encode(photo).decode("ascii")
        record = self.ok(self.route, "PUT", self.case | {"items": [self.case["items"][0] | {"image_data": encoded}]})
        return record["project"]["items"][0]["image_id"]

    def photos_stored(self):
        with catalog.connect(self.db) as db:
            return {row["id"]: row["content"] for row in db.execute("SELECT id,content FROM device_images")}

    def test_add_keep_replace_remove_with_same_project_scope(self):
        red = _photo((180, 15, 23))
        blue = _photo((1, 2, 180))
        first = self.attach(red)
        url = self.route + "/device-images/" + first
        status, r, headers = self.call(url)
        self.assertEqual((status, r), (200, red))
        self.assertEqual(headers.get_content_type(), "image/png")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(headers["Content-Disposition"])
        self.assertEqual(self.call("/api/projects/" + self.b["id"] + "/device-images/" + first)[0], 404)
        self.assertEqual(self.ok(self.route + "/materials")["total"], 0)
        project = self.ok(self.route)["project"]
        self.assertNotIn("image_data", project["items"][0])
        self.assertNotIn("image_id", self.ok("/api/projects")["projects"][0])
        with catalog.connect(self.db) as db:
            raw = db.execute("SELECT data FROM projects WHERE id=?", (self.a["id"],)).fetchone()["data"]
            self.assertNotIn("image_data", raw)
            self.assertNotIn(b64encode(red).decode(), raw)

        item = project["items"][0] | {"name": "手持流量计"}
        kept = self.ok(self.route, "PUT", self.case | {"items": [item]})["project"]["items"][0]
        self.assertEqual(kept["image_id"], first)
        self.assertEqual(self.ok(url), red)
        newer = self.ok(self.route, "PUT", self.case | {"items": [
            kept | {"image_data": b64encode(blue).decode()},
        ]})["project"]["items"][0]["image_id"]
        self.assertNotEqual(newer, first)
        self.assertEqual(self.photos_stored(), {newer: blue})
        self.assertEqual(self.call(url)[0], 404)
        new_url = self.route + "/device-images/" + newer
        self.assertEqual(self.ok(new_url), blue)

        self.ok(self.route, "PUT", self.case | {"items": [kept | {"image_id": ""}]})
        self.assertEqual(self.photos_stored(), {})
        self.assertEqual(self.call(new_url)[0], 404)

        last = self.attach(red)
        self.ok(self.route, "PUT", self.case | {"items": []})
        self.assertEqual(self.photos_stored(), {})
        self.assertEqual(self.call(self.route + "/device-images/" + last)[0], 404)

    def test_reject_non_device_duplicate_and_oversize_without_change(self):
        png = _photo((7, 7, 7))
        picture = self.attach(png)
        item = self.case["items"][0] | {"image_id": picture}
        oversized = b64encode(_photo((9, 9, 9), width=1601)).decode()
        for items in (
            [item | {"type": "service"}],
            [item, item | {"name": "温度计"}],
            [item | {"image_data": oversized}],
            [item | {"image_data": b64encode(b"plain text fixture").decode()}],
        ):
            self.assertEqual(self.call(self.route, "PUT", self.case | {"items": items})[0], 400)
            self.assertEqual(self.photos_stored(), {picture: png})
        other = "/api/projects/" + self.b["id"]
        self.assertEqual(self.call(other, "PUT", self.case | {"code": "Q-设备", "items": [item]})[0], 400)

    def test_v2_upgrade_and_atomic_rollback_after_image_write(self):
        # Emulate a prior v2 installation with existing records and no photo table.
        with catalog.connect(self.db) as db:
            db.execute("DROP TABLE device_images")
        catalog.initialize(self.db)
        with catalog.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(self.ok(self.route)["project"]["items"][0]["name"], "流量计")
        before = self.attach(_photo((3, 4, 5)))
        original = self.photos_stored()
        with catalog.connect(self.db) as db:
            db.execute("""CREATE TRIGGER fixture_summary_failure BEFORE UPDATE ON project_catalog
                          BEGIN SELECT RAISE(ABORT,'synthetic transaction failed'); END""")
        changed = self.case | {"items": [self.case["items"][0] | {
            "image_id": before, "image_data": b64encode(_photo((30, 40, 50))).decode(),
        }]}
        self.assertEqual(self.call(self.route, "PUT", changed)[0], 409)
        self.assertEqual(self.photos_stored(), original)
        self.assertEqual(self.ok(self.route)["project"]["items"][0]["image_id"], before)
