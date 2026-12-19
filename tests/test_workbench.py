"""Test the same loopback routes used by the UI with synthetic documents."""
from base64 import b64encode
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import zlib

from promaga import catalog, formats
from promaga.server import HTTPServer, Service

def bytes64(data):
    return b64encode(data).decode()

def png():
    def chunk(kind, body):
        return struct.pack(">I",len(body)) + kind + body + struct.pack(">I",zlib.crc32(kind+body))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",2,1,8,6,0,0,0)) + chunk(
        b"IDAT",zlib.compress(b"\0\x12\x30\x55\xff\xff\xff\xff\x00")) + chunk(b"IEND",b"")

class Workbench(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
        self.db=self.directory/"promaga.sqlite3"
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        catalog.initialize(self.db)
        self.http=HTTPServer(("127.0.0.1",0),Service(self.db))
        self.url=f"http://127.0.0.1:{self.http.server_port}"
        self.thread=Thread(target=self.http.serve_forever,args=(0.05,),daemon=True)
        self.thread.start()

    def stop(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(1)

    def call(self, path, method="GET", body=None, headers=None):
        hdr={"Content-Type":"application/json","X-Promaga":"1"} | (headers or {}) if body is not None else (headers or {})
        raw=json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        request=Request(self.url+path, data=raw, method=method, headers=hdr)
        try:
            response=urlopen(request,timeout=8)
        except HTTPError as exc:
            response=exc
        with response as r:
            content=r.read()
            return r.status, json.loads(content) if r.headers.get_content_type()=="application/json" else content, r.headers

    def ok(self,path,method="GET",body=None):
        status,data,_=self.call(path,method,body)
        self.assertEqual(status,200,data)
        return data

    def create_project(self):
        self.data={
            "name":"冷却车间 & 供水升级", "code":"P-042", "status":"active", "party_a":"演示业主",
            "party_b":"演示服务方", "order_no":"SO-003", "date":"2026-12-18", "amount":"128.50",
            "fields":{"负责人":"陈工"}, "items":[
                {"type":"equipment","name":"流量计","spec":"DN20","quantity":"2","unit":"台","unit_price":"46.20"},
                {"type":"service","name":"现场培训","quantity":"1","unit":"次","unit_price":"36.10"}
            ]
        }
        return self.ok("/api/projects","POST",self.data)["project"]

    def create_template(self, kind):
        original=self.ok("/api/samples/"+kind)
        template=self.ok("/api/templates","POST",{"name":"合同样例."+kind,"data":bytes64(original)})["template"]
        self.assertIn("项目名称",{m["key"] for m in template["markers"]})
        bindings=template["bindings"] | {"手写备注":{"kind":"blank"},"授权签名":{"kind":"signature"}}
        template=self.ok("/api/templates/"+template["id"]+"/bindings","PUT",{"bindings":bindings,"expected_revision":1})["template"]
        self.assertEqual(template["revision"],2)
        current,_,_=self.call("/api/templates/"+template["id"]+"/bindings","PUT",{"bindings":bindings,"expected_revision":1})
        self.assertEqual(current,409)
        return template

    def test_startup_required_fields_zero_and_legacy_edits(self):
        valid = {
            "name": "设备更换", "direction": "party_a", "party_a": "需求方", "party_b": "交付方",
            "contract_no": "HT-202", "order_no": "DD-101", "order_amount": "0.00", "tax_rate": "0",
        }
        for key, bad in [
            ("direction", ""), ("direction", "missing"), ("party_a", ""), ("party_b", ""),
            ("contract_no", ""), ("order_no", ""), ("order_amount", ""), ("order_amount", "-0.01"),
            ("order_amount", "1.001"), ("order_amount", "1000000000000"), ("tax_rate", ""),
            ("tax_rate", "-1"), ("tax_rate", "100.0001"), ("tax_rate", "2.12345"),
        ]:
            with self.subTest(key=key, bad=bad):
                self.assertEqual(self.call("/api/projects", "POST", valid | {key: bad})[0], 400)
        first = self.ok("/api/projects", "POST", valid)["project"]
        second = self.ok("/api/projects", "POST", valid | {"direction": "party_b", "tax_rate": "100"})["project"]
        self.assertRegex(first["code"], r"^PRJ-[A-F0-9]{12}$")
        self.assertNotEqual(first["code"], second["code"])
        self.assertEqual((first["order_amount"], first["tax_rate"], first["amount"]), ("0.00", "0", ""))
        self.assertEqual(second["tax_rate"], "100")
        pid = "/api/projects/" + first["id"]
        edited = self.ok(pid, "PUT", {"name": "旧版页面编辑", "code": first["code"], "amount": "125.00"})["project"]
        for key in catalog.STARTUP_FIELDS + ("party_a", "party_b", "order_no"):
            self.assertEqual(edited[key], first[key])
        self.assertEqual(edited["amount"], "125.00")
        updated = self.ok(pid, "PUT", {"notes": "只改单一旧字段"})["project"]
        self.assertEqual((updated["amount"], updated["order_no"]), ("125.00", first["order_no"]))
        self.assertEqual(self.call(pid, "PUT", {"name": "不能清空方向", "code": first["code"], "direction": ""})[0], 400)
        for values in [{"line_amount": "-1"}, {"line_amount": "1.001"}, {"tax_rate": "101"}, {"tax_rate": "0.00001"}]:
            with self.subTest(values=values):
                data = valid | {"items": [{"type": "equipment", "name": "合成设备"} | values]}
                self.assertEqual(self.call("/api/projects", "POST", data)[0], 400)

        old = self.create_project()
        # Mimic an actual earlier JSON row without any additive keys.
        with catalog.connect(self.db) as db:
            raw = json.loads(db.execute("SELECT data FROM projects WHERE id=?", (old["id"],)).fetchone()[0])
            for key in catalog.STARTUP_FIELDS:
                del raw[key]
            for item in raw["items"]:
                for key in catalog.ITEM_FINANCIAL_FIELDS:
                    del item[key]
            db.execute("UPDATE projects SET data=? WHERE id=?", (catalog.dump(raw), old["id"]))
        old_path = "/api/projects/" + old["id"]
        read_old = self.ok(old_path)["project"]
        self.assertEqual([read_old[key] for key in catalog.STARTUP_FIELDS], ["", "", "", ""])
        self.assertEqual(read_old["items"][0]["line_amount"], "")
        self.assertEqual((read_old["amount"], read_old["order_no"]), ("128.50", "SO-003"))
        old_edited = self.ok(old_path, "PUT", self.data | {"direction": "", "notes": "仍可编辑的旧档"})["project"]
        self.assertEqual(old_edited["direction"], "")
        self.assertEqual(old_edited["items"][0]["name"], "流量计")

    def test_new_and_legacy_amounts_render_independently_in_docx_and_xlsx(self):
        body = {
            "name": "报表合成件", "direction": "party_b", "party_a": "设备方", "party_b": "售后方",
            "contract_no": "CT-9876", "order_no": "ORD-4567", "order_amount": "321.09", "tax_rate": "13.0125",
            "amount": "777.77", "items": [
                {"type": "equipment", "name": "测试设备", "quantity": "2", "unit_price": "8.70",
                 "line_amount": "19.23", "tax_rate": "0"},
                {"type": "service", "name": "测试服务", "quantity": "3", "unit_price": "9.10",
                 "line_amount": "22.34", "tax_rate": "6.2"},
            ],
        }
        proj = self.ok("/api/projects", "POST", body)["project"]
        old = self.create_project()
        tokens = ["项目方向", "甲方名称", "乙方名称", "合同号", "合同编号", "订单号", "订单金额", "订单税率", "项目金额",
                  "equipment.1.line_amount", "equipment.1.tax_rate", "service.1.line_amount",
                  "service.1.tax_rate", "设备总额", "服务总额", "items.2.line_amount"]
        values = ["对乙方", "设备方", "售后方", "CT-9876", "CT-9876", "ORD-4567", "321.09", "13.0125", "777.77",
                  "19.23", "0", "22.34", "6.2", "17.40", "27.30", "22.34"]
        empty_old = {"项目方向", "合同号", "合同编号", "订单金额", "订单税率", "equipment.1.line_amount",
                     "equipment.1.tax_rate", "service.1.line_amount", "service.1.tax_rate", "items.2.line_amount"}
        for kind in ("docx", "xlsx"):
            raw = formats.read_office(self.ok("/api/samples/" + kind), kind)
            markers = ["{{" + x + "}}" for x in tokens]
            main = "word/document.xml" if kind == "docx" else "xl/worksheets/sheet1.xml"
            xml = raw[main].decode()
            if kind == "docx":
                rows = "".join(f"<w:p><w:r><w:t>{marker}</w:t></w:r></w:p>" for marker in markers)
                xml = xml.replace("<w:sectPr>", rows + "<w:sectPr>")
            else:
                rows = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{marker}</t></is></c></row>'
                               for i, marker in enumerate(markers, 30))
                xml = xml.replace("</sheetData>", rows + "</sheetData>")
            raw[main] = xml.encode()
            upload = self.ok("/api/templates", "POST", {"name": "合成费用." + kind,
                             "data": bytes64(formats.write_office(raw))})["template"]
            for token in tokens:
                self.assertEqual(upload["bindings"][token]["kind"], "field", token)
            bindings = upload["bindings"] | {"手写备注": {"kind": "blank"}, "授权签名": {"kind": "blank"}}
            self.ok("/api/templates/" + upload["id"] + "/bindings", "PUT", {"bindings": bindings})
            for project in (proj, old):
                path = "/api/projects/" + project["id"] + "/generate"
                out = self.ok(path, "POST", {"template_id": upload["id"]})["output"]
                content = self.ok("/api/outputs/" + out["id"] + "/download")
                self.assertEqual(hashlib.sha256(content).hexdigest(), out["sha256"])
                output = ET.fromstring(formats.read_office(content, kind)[main])
                self.assertNotIn("{{", "".join(output.itertext()))
                if kind == "docx":
                    tail = ["".join(p.itertext()) for p in output.findall(".//{*}p")][-len(tokens):]
                    if project == proj:
                        self.assertEqual(tail, values)
                    else:
                        self.assertTrue(all(tail[i] == "" for i, k in enumerate(tokens) if k in empty_old))
                else:
                    added = [output.find(f".//{{*}}c[@r='A{i}']") for i in range(30, 30 + len(tokens))]
                    if project == proj:
                        for index, (cell, expected) in enumerate(zip(added, values)):
                            if index < 6:
                                self.assertEqual("".join(cell.itertext()), expected)
                            else:
                                self.assertEqual(float(cell.find("{*}v").text), float(expected))
                    else:
                        self.assertTrue(all(not "".join(added[i].itertext()) for i, k in enumerate(tokens) if k in empty_old))

    def test_project_to_two_office_snapshots_and_restart(self):
        project=self.create_project()
        pid="/api/projects/"+project["id"]
        templates={kind:self.create_template(kind) for kind in ("docx","xlsx")}
        recorded={}
        for kind,tpl in templates.items():
            body={"template_id":tpl["id"],"signatures":{"授权签名":{"name":"授权.png","data":bytes64(png())}}}
            status, error, _=self.call(pid+"/generate","POST",body)
            self.assertEqual(status,400)
            self.assertIn("获授权",error["error"])
            out=self.ok(pid+"/generate","POST",body|{"signature_confirmed":True})["output"]
            output="/api/outputs/"+out["id"]
            content=self.ok(output+"/download")
            self.assertEqual(hashlib.sha256(content).hexdigest(),out["sha256"])
            receipt=self.ok(output+"/receipt")
            self.assertEqual(receipt["sha256"],out["sha256"])
            self.assertEqual(receipt["template_revision"],2)
            self.assertIn("授权签名",receipt["signature_sha256"])
            parts=formats.read_office(content,kind)
            self.assertTrue(any(n.endswith(".png") for n in parts))
            main="word/document.xml" if kind=="docx" else "xl/worksheets/sheet1.xml"
            xml=ET.fromstring(parts[main])
            text="|".join(xml.itertext())
            self.assertIn("冷却车间 & 供水升级",text)
            self.assertNotIn("{{",text)
            if kind=="xlsx":
                self.assertIn("SUM(B5:B6)",text)
                self.assertIn("92.4",text)
                self.assertIn("36.1",text)
                self.assertTrue(any(n.startswith("xl/drawings/") for n in parts))
            else:
                self.assertIn("流量计 × 2 台",text)
                self.assertIn("现场培训 × 1 次",text)
                self.assertIn("补充说明：",text)
                self.assertIn("128.50",text)
            recorded[output] = content

        project2=self.ok(pid,"PUT",self.data | {"name":"下次交付更新"})["project"]
        self.assertEqual(len(project2["outputs"]),2)
        self.stop()
        self.start()
        for output, old in recorded.items():
            self.assertEqual(self.ok(output+"/download"),old)
        later=self.ok(pid+"/generate","POST",{"template_id":templates["docx"]["id"]})["output"]
        generated=formats.read_office(self.ok("/api/outputs/"+later["id"]+"/download"),"docx")
        self.assertIn("下次交付更新".encode(),generated["word/document.xml"])
        self.assertFalse(any(n.endswith(".png") for n in generated))

    def test_material_lifecycle_and_local_write_policy(self):
        project=self.create_project()
        p="/api/projects/"+project["id"]
        ordinary=b"demo,qty\nwidget,2\n"
        material=self.ok(p+"/materials","POST",{"name":"项目明细.csv","party":"party_b","category":"报价","data":bytes64(ordinary)})["material"]
        self.assertEqual(self.ok(p)["project"]["materials"][0]["party"],"party_b")
        key="/api/materials/"+material["id"]
        status,data,headers=self.call(key+"/download")
        self.assertEqual((status,data),(200,ordinary))
        self.assertEqual(headers["Content-Type"],"application/octet-stream")
        self.assertTrue(headers["Content-Disposition"].startswith("attachment;"))
        self.ok(key+"/remove","POST",{})
        self.assertEqual(self.call(key+"/download")[0],404)
        for headers in ({"X-Promaga":""},{"Origin":"https://other.invalid"},{"Host":"other.invalid"}):
            self.assertEqual(self.call("/api/projects","POST",self.data,headers)[0],403)
        self.assertEqual(self.call("/api/projects","POST",self.data | {"code":"p-042"})[0],409)
        self.assertIn("default-src 'self'",self.call("/")[2]["Content-Security-Policy"])

    def test_local_consistent_backup_without_overwrite(self):
        p=self.create_project()
        target=self.directory/"backup.sqlite3"
        args=[sys.executable,"-m","promaga","--data",str(self.directory),"--backup",str(target)]
        result=subprocess.run(args,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        with closing(sqlite3.connect(target)) as conn:
            self.assertEqual(conn.execute("SELECT id FROM projects").fetchone()[0], p["id"])
        prior=target.read_bytes()
        self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
        self.assertEqual(target.read_bytes(),prior)
