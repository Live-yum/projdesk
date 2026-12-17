"""Shape/IO regression checks for the bounded project workbench."""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promaga import catalog as c
from promaga.samples import make_sample
from promaga.server import Service

class ListingTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"data.sqlite3"
        self.service=Service(self.path)

    def init(self):
        c.initialize(self.path)

    def create(self, data):
        return self.service.request("POST","/api/projects",data)["project"]

    def route(self, path, **query):
        return self.service.request("GET",path,{},query)

    def test_v1_backfill_preserves_existing_project_and_document(self):
        original=c.project_from_input({"name":"旧合同台账","code":"V1-01","party_a":"甲方备件",
            "fields":{"地点":"合成车间"},"items":[{"type":"equipment","name":"变频柜"}]})
        pid,tid,mid,oid=(c.new_id() for _ in range(4))
        t=c.now()
        signed_out=make_sample("docx")
        material=b"synthetic old material\n"
        digest=sha256(signed_out).hexdigest()
        with c.connect(self.path) as db:
            db.executescript(c.SCHEMA)
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO projects VALUES(?,?,?,?,?)",(pid,original["code"],c.dump(original),t,t))
            db.execute("INSERT INTO materials VALUES(?,?,?,?,?,?,?,?)",(mid,pid,"旧材料.txt","合同","party_a",len(material),material,t))
            db.execute("INSERT INTO templates VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (tid,"旧母版.docx","docx",len(signed_out),signed_out,"[]","{}",3,digest,t,t))
            db.execute("INSERT INTO outputs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (oid,pid,tid,"旧母版.docx",3,"旧成品.docx","docx",len(signed_out),signed_out,digest,"{}",t))
        self.init()
        self.init() # Opening an updated database must not rewrite the same rows.
        self.assertEqual([i["id"] for i in self.route("/api/projects",q="备件")["projects"]],[pid])
        p=self.route("/api/projects/"+pid)["project"]
        self.assertEqual((p["fields"],p["items"],p["material_count"],p["output_count"]),
                         (original["fields"],original["items"],1,1))
        self.assertEqual(self.route("/api/materials/"+mid+"/download").content,material)
        self.assertEqual(sha256(self.route("/api/outputs/"+oid+"/download").content).hexdigest(),digest)
        with c.connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM project_catalog").fetchone()[0],1)

    def test_project_pagination_does_not_decode_project_details(self):
        self.init()
        items=[{"type":"equipment","name":f"离线设备{i}","notes":"测试资料"*50} for i in range(30)]
        for i in range(46):
            self.create({"name":f"工作台 {i:02d}","code":f"PRJ-{i:02d}",
                         "status":"active" if i%2 else "done","party_a":"ＡＣＭＥ 集团" if i==19 else "业务甲方",
                         "party_b":"B100%_ 服务部" if i==18 else "业务乙方",
                         "notes":"独立详情不应读取","items":items})
        # Avoid a per-row full JSON decode and prove that changing details does
        # not grow list responses. The query plan assertion uses a named index
        # rather than time thresholds that vary between machines.
        with patch.object(c,"project_view", side_effect=AssertionError("decoded entire project")):
            a=self.route("/api/projects")
            b=self.route("/api/projects",page="2")
            last=self.route("/api/projects",page="90")
            self.assertEqual([len(x["projects"]) for x in (a,b,last)],[20,20,6])
            self.assertEqual((a["total"],last["page"]),(46,3))
            ids=[r["id"] for x in (a,b,last) for r in x["projects"]]
            self.assertEqual(len(set(ids)),46)
            self.assertTrue(all("items" not in r and "notes" not in r for x in (a,b,last) for r in x["projects"]))
            self.assertEqual([r["code"] for r in self.route("/api/projects",q="acME 集团",status="active")["projects"]],
                             ["PRJ-19"])
            self.assertEqual([r["code"] for r in self.route("/api/projects",q="100%_")["projects"]],
                             ["PRJ-18"])
            self.assertEqual(self.route("/api/projects",q="100XX")["total"],0)
        with c.connect(self.path) as db:
            plan=" ".join(str(tuple(x)) for x in db.execute("EXPLAIN QUERY PLAN "
                "SELECT summary FROM project_catalog ORDER BY updated_at DESC,project_id DESC LIMIT 20"))
            self.assertIn("catalog_latest",plan)
        pid=self.route("/api/projects",q="PRJ-19")["projects"][0]["id"]
        self.service.request("PUT","/api/projects/"+pid,{"name":"新台账","code":"改号","party_a":"乙方已更新"})
        self.assertEqual(self.route("/api/projects",q="PRJ-19")["total"],0)
        self.assertEqual(self.route("/api/projects",q="乙方 已更新")["projects"][0]["code"],"改号")

    def test_material_and_output_lists_filter_and_keep_old_downloads(self):
        self.init()
        pid=self.create({"name":"归档项目","code":"ARC"})["id"]
        base="/api/projects/"+pid
        content=b"ordinary synthesized file data"
        for i in range(24):
            self.service.request("POST",base+"/materials",{"name":f"清单-{i:02d}.txt","category":"验收清单",
                    "party":"party_b" if i%2 else "party_a","data":b64encode(content).decode()})
        kind="xlsx"
        sample=make_sample(kind)
        tpl=self.service.request("POST","/api/templates",{"name":"最终报价.xlsx","data":b64encode(sample).decode()})["template"]
        mapping=tpl["bindings"] | {"手写备注":{"kind":"blank"},"授权签名":{"kind":"blank"}}
        self.service.request("PUT","/api/templates/"+tpl["id"]+"/bindings",{"bindings":mapping})
        for i in range(22):
            self.service.request("POST",base+"/generate",{"template_id":tpl["id"]})
        detail=self.route(base)["project"]
        self.assertEqual((len(detail["materials"]),len(detail["outputs"])),(20,20))
        self.assertEqual((detail["material_count"],detail["output_count"]),(24,22))
        materials=self.route(base+"/materials",q="验收 清单",party="party_b",page="2",page_size="6")
        self.assertEqual((materials["total"],materials["page"],len(materials["materials"])),(12,2,6))
        mid=materials["materials"][-1]["id"]
        self.assertEqual(self.route("/api/materials/"+mid+"/download").content,content)
        archive=self.route(base+"/outputs",kind="xlsx",q="最终 报价",page="2")
        self.assertEqual((archive["total"],archive["page"],len(archive["outputs"])),(22,2,2))
        old=archive["outputs"][-1]
        self.assertEqual(sha256(self.route("/api/outputs/"+old["id"]+"/download").content).hexdigest(),old["sha256"])
        self.assertEqual(self.route(base+"/outputs",kind="docx")["total"],0)
