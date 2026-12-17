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
