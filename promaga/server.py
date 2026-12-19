"""Single-computer HTTP application. No network-facing mode by default."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import BoundedSemaphore
from urllib.parse import parse_qs, quote, urlsplit

from . import catalog as c
from . import device_images, formats, listing, office_word, office_excel, tasks
from .samples import make_sample

UI_ASSET = re.compile(r"/ui/assets/([A-Za-z0-9_-]+\.(js|css))\Z")
UI_TYPES = {"js":"text/javascript; charset=utf-8", "css":"text/css; charset=utf-8"}
DEFAULT_UI = Path(__file__).with_name("ui_dist")
UI_NONCE_TOKEN = b"PROMAGA_STYLE_NONCE"
OFFICE_MIME = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
RENDERER = {"docx": office_word, "xlsx": office_excel}
MAX_REQUEST = 18 << 20
DATE_FIELDS = "id, name, kind, revision, size, sha256, markers, bindings, created_at, updated_at"
OUTPUT_FIELDS = "id, name, kind, template_name, template_revision, size, sha256, created_at"
ALLOWED_HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[1-9][0-9]{0,4})?\Z", re.I)
OFFICE_SLOT = BoundedSemaphore(2)

class APIError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status

@dataclass
class Data:
    content: bytes
    mime: str
    filename: str = ""
    style_nonce: str = ""
    cached_asset: bool = False
    encoding: str = ""

def supports_gzip(header):
    for value in header.lower().split(","):
        token, *parameters = map(str.strip, value.split(";"))
        if token != "gzip":
            continue
        weight = next((x[2:] for x in parameters if x.startswith("q=")), "1")
        try:
            if 0 < float(weight) <= 1:
                return True
        except ValueError:
            continue
    return False


def one(db, query, args, missing):
    row = db.execute(query, args).fetchone()
    if row is None:
        raise APIError(404, missing)
    return row

def id_value(value):
    if not isinstance(value, str) or not c.ID.fullmatch(value):
        raise APIError(404, "找不到记录。")
    return value

def process_office(call):
    if not OFFICE_SLOT.acquire(blocking=False):
        raise APIError(429, "另有文件正在处理，请稍后重试。")
    try:
        return call()
    finally:
        OFFICE_SLOT.release()

def project_detail(db, project_id):
    if not db.in_transaction:
        db.execute("BEGIN")
    project = c.project_view(one(db, "SELECT * FROM projects WHERE id=?", (project_id,), "找不到项目。"))
    materials = listing.materials(db,project_id,{})
    outputs = listing.outputs(db,project_id,{})
    project["materials"], project["material_count"] = materials["materials"], materials["total"]
    project["outputs"], project["output_count"] = outputs["outputs"], outputs["total"]
    return project

def bindings_for(payload, markers):
    bindings = c.as_dict(payload.get("bindings"), "绑定表")
    keys = {m["key"] for m in markers}
    if len(bindings) > len(keys) or not set(bindings).issubset(keys):
        raise ValueError("绑定字段与当前模板不一致。")
    out = {}
    for key, item in bindings.items():
        item = c.as_dict(item, "绑定设置")
        if item.get("kind") in ("blank", "signature"):
            out[key] = {"kind":item["kind"]}
        elif item.get("kind") == "field":
            if not c.field_source(item.get("source")):
                raise ValueError(f"「{key}」连接到未知项目字段。")
            out[key] = {"kind":"field", "source":item["source"]}
        elif item.get("kind") == "fixed":
            out[key] = {"kind":"fixed", "value":c.text(item.get("value", ""), "固定文字", 3000, strip=False)}
        else:
            raise ValueError(f"请选择「{key}」的绑定类型。")
    return out

def template_scan(content, kind):
    discovered = RENDERER[kind].scan(formats.read_office(content, kind))
    if len(discovered) > 4000:
        raise ValueError("模板占位位置超过 4,000 个，请拆分模板。")
    markers = {}
    for d in discovered:
        if not c.KEY.fullmatch(d["key"]):
            raise ValueError("占位字段长度上限 64 字，只接受文字、数字、点、短横线或下划线。")
        places = markers.setdefault(d["key"], [])
        if d["location"] not in places and len(places) < 20:
            places.append(d["location"])
    if not markers:
        raise ValueError("未找到 {{字段}} 标记。请在 Word 段落或 Excel 单元格内添加标记后重试。")
    if len(markers) > 200:
        raise ValueError("每个模板最多 200 个不同字段，请拆分模板。")
    return [{"key":k, "locations":v} for k,v in markers.items()]

def generate(path, project_id, payload):
    tid = id_value(payload.get("template_id"))
    with c.connect(path) as db:
        db.execute("BEGIN")
        project = c.project_view(one(db, "SELECT * FROM projects WHERE id=?", (project_id,), "找不到项目。"))
        template = one(db, "SELECT * FROM templates WHERE id=?", (tid,), "找不到模板。")
    bindings = json.loads(template["bindings"])
    keys = [m["key"] for m in json.loads(template["markers"])]
    missing = [k for k in keys if k not in bindings]
    if missing:
        raise ValueError("请先保存所有字段绑定。未设置：" + "、".join(missing[:8]))
    permitted = {k for k,b in bindings.items() if b["kind"]=="signature"}
    supplied = c.as_dict(payload.get("signatures", {}), "签名图设置")
    if not set(supplied).issubset(permitted) or len(supplied) > 8:
        raise ValueError("请选择模板已有的签名位置，一次最多放入 8 张 PNG。")
    if supplied and payload.get("signature_confirmed") is not True:
        raise ValueError("放入签名图前，请确认本次使用已获授权。")
    kind = template["kind"]
    values, pictures, signatures = {}, {}, {}
    for k in keys:
        rule = bindings[k]
        if rule["kind"] == "field":
            values[k] = c.resolve_field(project, rule["source"], for_excel=kind == "xlsx")
        elif rule["kind"] == "fixed":
            values[k] = rule["value"]
        elif k in supplied:
            item = c.as_dict(supplied[k], "签名图")
            try:
                pic = formats.read_signature(c.decode(item.get("data"), c.MAX_SIGNATURE))
            except ValueError as exc:
                raise ValueError(f"「{k}」：{exc}") from exc
            pictures[k] = pic
            signatures[k] = sha256(pic["data"]).hexdigest()
        else:
            values[k] = None
    def render():
        parts = formats.read_office(template["content"], kind)
        result = formats.write_office(RENDERER[kind].render(parts, values, pictures))
        formats.read_office(result, kind)
        return result
    result = process_office(render)
    record_id, created = c.new_id(), c.now()
    digest = sha256(result).hexdigest()
    basename = re.sub(r'[\\/:*?"<>|\s]+', "-", project["code"] + "-" + template["name"].rsplit(".", 1)[0]).strip(".-")[:92]
    name = f"{basename or 'promaga'}-{record_id[:8]}.{kind}"
    # Archive metadata excludes signature image bytes and duplicated project
    # content. The generated file itself is the immutable historical snapshot.
    receipt = {
        "sha256":digest, "project_id":project_id, "project_updated_at":project["updated_at"],
        "template_id":tid, "template_name":template["name"], "template_revision":template["revision"],
        "template_sha256":template["sha256"], "signature_sha256":signatures, "created_at":created,
    }
    with c.connect(path) as db:
        db.execute("""INSERT INTO outputs(id,project_id,template_id,template_name,template_revision,name,kind,
                    size,content,sha256,receipt,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (record_id,project_id,tid,template["name"],template["revision"],name,kind,len(result),result,digest,c.dump(receipt),created))
        return c.output_view(db.execute(f"SELECT {OUTPUT_FIELDS} FROM outputs WHERE id=?", (record_id,)).fetchone())

class Service:
    def __init__(self, database):
        self.database = database

    def request(self, method, route, payload, query=None):
        query = query or {}
        parts = route.strip("/").split("/")
        if parts == ["healthz"] and method == "GET":
            return {"ok":True}
        if parts[0] != "api":
            raise APIError(404,"页面不存在。")
        tail = parts[1:]
        if tail[:1] == ["samples"] and len(tail) == 2 and method == "GET" and tail[1] in RENDERER:
            kind = tail[1]
            return Data(make_sample(kind), OFFICE_MIME[kind], f"Promaga-示例.{kind}")
        if len(tail) == 3 and tail[0] == "projects" and tail[2] == "generate" and method == "POST":
            return {"output":generate(self.database, id_value(tail[1]), payload)}
        if tail == ["templates"] and method == "POST":
            name = c.filename(payload.get("name"))
            kind = name.rsplit(".",1)[-1].lower()
            if kind not in RENDERER or "." not in name:
                raise ValueError("请选择 .docx 或 .xlsx 文件。")
            content = c.decode(payload.get("data"), c.MAX_UPLOAD)
            markers = process_office(lambda: template_scan(content, kind))
            suggested = {m["key"]: {"kind":"field", "source":c.ALIASES.get(m["key"], m["key"])}
                         for m in markers if field_source_or_alias(m["key"])}
            tid, created = c.new_id(), c.now()
            with c.connect(self.database) as db:
                db.execute("""INSERT INTO templates(id,name,kind,size,content,markers,bindings,revision,sha256,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,1,?,?,?)""",(tid,name,kind,len(content),content,c.dump(markers),c.dump(suggested),sha256(content).hexdigest(),created,created))
                return {"template": c.template_view(db.execute(f"SELECT {DATE_FIELDS} FROM templates WHERE id=?", (tid,)).fetchone())}
        with c.connect(self.database) as db:
            if tail == ["projects"]:
                if method == "GET":
                    return listing.projects(db,query)
                if method == "POST":
                    project = c.project_from_input(payload, creating=True)
                    device_images.restrict_create(payload)
                    pid,t = c.new_id(),c.now()
                    if project["direction"] and not payload.get("code", "").strip():
                        db.execute("BEGIN IMMEDIATE")
                        while db.execute("SELECT 1 FROM projects WHERE code=?", (project["code"],)).fetchone():
                            project["code"] = c.project_code()
                    db.execute("INSERT INTO projects(id,code,data,created_at,updated_at) VALUES(?,?,?,?,?)",
                               (pid,project["code"],c.dump(project),t,t))
                    listing.update_project(db,pid,project,t,t)
                    return {"project":project_detail(db,pid)}
            if tail[:1] == ["projects"] and len(tail) >= 2:
                pid = id_value(tail[1])
                if len(tail) == 2 and method == "GET":
                    return {"project":project_detail(db,pid)}
                if len(tail) == 2 and method == "PUT":
                    db.execute("BEGIN IMMEDIATE")
                    prior = one(db, "SELECT * FROM projects WHERE id=?", (pid,), "找不到项目。")
                    project = c.project_from_input(payload, existing=c.project_view(prior))
                    photos = device_images.prepare(db,pid,payload.get("items",project["items"]),project["items"])
                    updated = c.now()
                    row = db.execute("UPDATE projects SET code=?,data=?,updated_at=? WHERE id=? RETURNING created_at",
                                     (project["code"],c.dump(project),updated,pid)).fetchone()
                    if row is None:
                        raise APIError(404,"找不到项目。")
                    device_images.store(db,pid,photos)
                    listing.update_project(db,pid,project,row["created_at"],updated)
                    return {"project":project_detail(db,pid)}
                if len(tail) == 4 and tail[2] == "device-images" and method == "GET":
                    photo = device_images.read(db,pid,id_value(tail[3]))
                    if photo is None:
                        raise APIError(404,"找不到设备图片。")
                    return Data(photo, "image/png")
                if tail[2:] in (["materials"], ["outputs"]) and method == "GET":
                    one(db, "SELECT id FROM projects WHERE id=?", (pid,), "找不到项目。")
                    return (listing.materials if tail[2] == "materials" else listing.outputs)(db,pid,query)
                if tail[2:3] == ["tasks"]:
                    return tasks.route(db,method,pid,tail[3:],payload,query)
                if tail[2:] == ["materials"] and method == "POST":
                    one(db, "SELECT id FROM projects WHERE id=?", (pid,), "找不到项目。")
                    name = c.filename(payload.get("name"))
                    category = c.text(payload.get("category",""),"材料分类",48, True)
                    party = payload.get("party")
                    if party not in ("party_a","party_b","internal"):
                        raise ValueError("请选择材料归属。")
                    raw = c.decode(payload.get("data"), c.MAX_UPLOAD)
                    mid,t = c.new_id(),c.now()
                    db.execute("INSERT INTO materials VALUES(?,?,?,?,?,?,?,?)",(mid,pid,name,category,party,len(raw),raw,t))
                    return {"material":c.material_view(db.execute(
                        f"SELECT {listing.MATERIAL_COLUMNS} FROM materials WHERE id=?",(mid,)).fetchone())}
            if tail[:1] == ["materials"] and len(tail) == 3:
                mid = id_value(tail[1])
                if method=="POST" and tail[2]=="remove":
                    if db.execute("DELETE FROM materials WHERE id=?", (mid,)).rowcount != 1:
                        raise APIError(404, "找不到材料。")
                    return {"ok":True}
                if method=="GET" and tail[2]=="download":
                    row=one(db,"SELECT name,content FROM materials WHERE id=?", (mid,), "找不到材料。")
                    return Data(row["content"], "application/octet-stream", row["name"])
            if tail == ["templates"] and method=="GET":
                return {"templates":[c.template_view(r) for r in db.execute(
                    f"SELECT {DATE_FIELDS} FROM templates ORDER BY updated_at DESC,id DESC")]}
            if tail[:1] == ["templates"] and len(tail)==3 and tail[2]=="bindings" and method=="PUT":
                tid = id_value(tail[1])
                db.execute("BEGIN IMMEDIATE")
                row = one(db, f"SELECT {DATE_FIELDS} FROM templates WHERE id=?", (tid,), "找不到模板。")
                if "expected_revision" in payload and payload["expected_revision"] != row["revision"]:
                    raise APIError(409,"模板绑定已被另一标签页更新，请重新打开核对。")
                bindings = bindings_for(payload,json.loads(row["markers"]))
                if bindings != json.loads(row["bindings"]):
                    db.execute("UPDATE templates SET bindings=?,revision=revision+1,updated_at=? WHERE id=?",
                               (c.dump(bindings),c.now(),tid))
                return {"template":c.template_view(db.execute(f"SELECT {DATE_FIELDS} FROM templates WHERE id=?", (tid,)).fetchone())}
            if tail[:1] == ["outputs"] and len(tail)==3 and method=="GET":
                oid = id_value(tail[1])
                if tail[2] == "download":
                    row=one(db,"SELECT name,kind,content FROM outputs WHERE id=?", (oid,), "找不到成品。")
                    return Data(row["content"],OFFICE_MIME[row["kind"]],row["name"])
                if tail[2] == "receipt":
                    return json.loads(one(db,"SELECT receipt FROM outputs WHERE id=?", (oid,), "找不到成品。")["receipt"])
        raise APIError(404,"该地址不存在。")

def field_source_or_alias(key):
    return key in c.ALIASES or c.field_source(key)

class HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, service, static=None):
        self.service = service
        self.static = static or DEFAULT_UI
        super().__init__(address, Handler)

class Handler(BaseHTTPRequestHandler):
    server_version = "Promaga"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Do not log individual URLs, names or payloads from this local app.
        return

    def deliver(self, status, response):
        if not isinstance(response, Data):
            response=Data(c.dump(response).encode(), "application/json; charset=utf-8")
        self.send_response(status)
        self.send_header("Content-Type",response.mime)
        self.send_header("Content-Length",str(len(response.content)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if response.cached_asset else "no-store")
        if response.cached_asset:
            self.send_header("Vary", "Accept-Encoding")
        if response.encoding:
            self.send_header("Content-Encoding", response.encoding)
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        style = "style-src 'self';"
        if response.style_nonce:
            # Ant Design Vue adds component styles with the ConfigProvider CSP nonce.
            # Its layout requires style attributes; script sources remain unchanged.
            style = f"style-src 'self' 'nonce-{response.style_nonce}'; style-src-attr 'unsafe-inline';"
        self.send_header("Content-Security-Policy", f"default-src 'self'; script-src 'self'; {style} img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'")
        if response.filename:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(response.filename,safe=""))
        self.end_headers()
        if response.content:
            self.wfile.write(response.content)

    def json_body(self):
        if self.headers.get("X-Promaga") != "1" or self.headers.get_content_type() != "application/json":
            raise APIError(403,"写入必须从 Promaga 的本地页面发起。")
        if self.headers.get("Transfer-Encoding"):
            raise APIError(400,"不支持分块请求正文。")
        try:
            length=int(self.headers.get("Content-Length","-1"))
        except ValueError as exc:
            raise APIError(400,"正文长度无效。") from exc
        if length<=0 or length>MAX_REQUEST:
            raise APIError(413,"单次提交文件或数据过大，或缺少正文。")
        self.connection.settimeout(30)
        try:
            content=self.rfile.read(length)
            if len(content)!=length:
                raise APIError(400,"正文不完整。")
            payload=json.loads(content)
        except (json.JSONDecodeError,UnicodeDecodeError,RecursionError) as exc:
            raise APIError(400,"请求正文不是有效 JSON。") from exc
        return c.as_dict(payload,"请求")

    def run(self, method):
        host=self.headers.get("Host","")
        try:
            url=urlsplit(self.path)
            if not ALLOWED_HOST.fullmatch(host) or url.netloc or url.scheme:
                raise APIError(403,"此服务仅接受 localhost 或 127.0.0.1 本地访问。")
            origin=self.headers.get("Origin")
            if self.headers.get("Sec-Fetch-Site") == "cross-site" or origin and origin != f"http://{host}":
                raise APIError(403,"不接受来自其他网站的请求。")
            route=url.path
            asset = UI_ASSET.fullmatch(route) if method == "GET" else None
            if method == "GET" and route == "/":
                try:
                    html = (self.server.static / "index.html").read_bytes()
                except FileNotFoundError as exc:
                    raise APIError(503, "前端未构建。请在 web 目录运行 npm ci 和 npm run build，或用 --ui-dir 指定本地预构建目录。") from exc
                if html.count(UI_NONCE_TOKEN) != 1:
                    raise APIError(503, "前端构建不完整，请重新构建 Promaga。")
                nonce = secrets.token_urlsafe(18)
                result = Data(html.replace(UI_NONCE_TOKEN, nonce.encode("ascii")), "text/html; charset=utf-8", style_nonce=nonce)
            elif asset:
                name, ext = asset.groups()
                local = self.server.static / "assets" / name
                if local.is_symlink():
                    raise APIError(404, "该前端文件不存在。")
                packed = local.with_name(name + ".gz")
                try:
                    if supports_gzip(self.headers.get("Accept-Encoding", "")) and not packed.is_symlink() and packed.is_file():
                        result = Data(packed.read_bytes(), UI_TYPES[ext], cached_asset=True, encoding="gzip")
                    else:
                        result = Data(local.read_bytes(), UI_TYPES[ext], cached_asset=True)
                except FileNotFoundError as exc:
                    raise APIError(404, "该前端文件不存在。") from exc
            else:
                if len(url.query) > 4096:
                    raise APIError(400, "查询参数过长。")
                parsed = parse_qs(url.query, keep_blank_values=True, max_num_fields=12, errors="strict")
                if any(len(values) != 1 for values in parsed.values()):
                    raise APIError(400,"同一查询条件不可重复。")
                query = {key:values[0] for key,values in parsed.items()}
                result=self.server.service.request(method,route,self.json_body() if method!="GET" else {},query)
            self.deliver(200,result)
        except (APIError,tasks.TaskError) as exc:
            self.deliver(exc.status,{"error":str(exc)})
        except ValueError as exc:
            self.deliver(400,{"error":str(exc)})
        except sqlite3.IntegrityError:
            self.deliver(409,{"error":"项目编号已存在，或关联记录已变化。"})
        except sqlite3.OperationalError:
            self.deliver(503,{"error":"本地数据库暂不可用，请检查数据目录权限及空间后重试。"})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return

    def do_GET(self):
        self.run("GET")

    def do_POST(self):
        self.run("POST")

    def do_PUT(self):
        self.run("PUT")

def main():
    parser=argparse.ArgumentParser(description="Promaga 本地项目管理工作台")
    parser.add_argument("--host",default=os.environ.get("PROMAGA_HOST","127.0.0.1"), choices=("127.0.0.1","0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PROMAGA_PORT","8765")))
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("PROMAGA_DATA","./data")))
    parser.add_argument("--ui-dir", type=Path, default=Path(os.environ.get("PROMAGA_UI_DIR", str(DEFAULT_UI))),
                        help="本地已构建的前端目录")
    parser.add_argument("--backup", type=Path, metavar="SQLITE_FILE", help="备份本地数据库到新文件")
    args=parser.parse_args()
    db=args.data/"promaga.sqlite3"
    if args.backup is not None:
        if not db.is_file() or args.backup.resolve()==db.resolve():
            parser.error("源数据库不存在，或目标与源文件相同。")
        try:
            fd=os.open(args.backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except OSError as exc:
            parser.error(f"无法创建备份目标（不会覆盖现有文件）：{exc}")
        os.close(fd)
        try:
            with c.connect(db) as source, c.connect(args.backup) as target:
                source.backup(target)
        except BaseException:
            args.backup.unlink(missing_ok=True)
            raise
        print("Local database backup completed.")
        return
    c.initialize(db)
    with HTTPServer((args.host,args.port),Service(db),args.ui_dir) as httpd:
        print(f"Promaga: http://127.0.0.1:{httpd.server_port}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
