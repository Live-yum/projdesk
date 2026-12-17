"""Run a deterministic, synthetic loopback HTTP benchmark.

From the repository directory, run:
    python scripts/bench_workbench.py
Pass --source /path/to/checkout to compare a different source tree.
For a migration comparison, seed an old checkout with --seed-only and pass
that fixture to --from-db on each run. The fixture is never modified.
"""
import argparse
import hashlib
from base64 import b64encode
from contextlib import closing
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from urllib.request import Request, urlopen
import sys

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
p.add_argument("--seed-only", metavar="NEW_SQLITE_FILE", type=Path,
               help="create the deterministic test DB, then exit (only use with the baseline checkout)")
p.add_argument("--from-db", metavar="SQLITE_FILE", type=Path,
               help="copy the provided test DB before startup; never change the original")
p.add_argument("--extras", action="store_true",
               help="measure optimized candidate's targeted material/output list endpoints as well")
p.add_argument("--projects", type=int, default=1200)
p.add_argument("--items", type=int, default=100)
p.add_argument("--requests", type=int, default=30)
p.add_argument("--list-query", default="", help="optional query string, e.g. ?page_size=30")
p.add_argument("--seed-via-api", action="store_true",
               help="seed through the app write service, including any derived project summaries")
a=p.parse_args()
sys.path.insert(0,str(a.source.resolve()))
from promaga import catalog as c
from promaga.server import HTTPServer, Service

def p95(values):
    return sorted(values)[(95*len(values)+99)//100-1]

with TemporaryDirectory() as d:
    db=Path(d)/"promaga.sqlite3"
    target=f"{1:032x}"
    material=f"{1:032x}"
    if a.from_db:
        if not a.from_db.is_file() or a.seed_only or a.seed_via_api:
            p.error("--from-db needs a fixture file and cannot be combined with seeding flags")
        with closing(sqlite3.connect(a.from_db)) as seed, closing(sqlite3.connect(db)) as target_db:
            seed.backup(target_db)
    with closing(sqlite3.connect(db)) as state:
        schema_before=state.execute("PRAGMA user_version").fetchone()[0]
    started=perf_counter()
    c.initialize(db)
    initialize_ms=(perf_counter()-started)*1000
    with closing(sqlite3.connect(db)) as state:
        schema_after=state.execute("PRAGMA user_version").fetchone()[0]
    if not a.from_db:
        rng=random.Random(42)
        size=8<<20
        raw=rng.randbytes(size)
        target=f"{1:032x}"
        material=f"{1:032x}"
        with c.connect(db) as conn:
            def projects():
                data={k:"" for k in c.BASE_FIELDS}
                data.update(party_a="客户 X",party_b="服务商 Y", status="active", order_no="X-102123", amount="1277.20", notes="技术、材料及交付工作记录。甲乙方签收日期待确认。"*40,
                            fields={"联系人":"本地演示", "地点":"东区"})
                data['items']=[dict(type="equipment" if i%2 else "service",name=f"温度检测和设备安装-{i}",spec=f"工业校准型号 DN-4210-{i}",quantity="2",unit="台",unit_price="46.20",notes="提交设备随机文件，安装调试、验收及技术服务。") for i in range(a.items)]
                for i in range(1,a.projects+1):
                    t=f"2026-09-{i%20+1:02d}T04:{i%60:02d}:{i%60:02d}.000Z"
                    code=f"DEMO-{i:05d}"
                    data.update(name=f"工业水改造一期 {i}", code=code)
                    yield f"{i:032x}",code,c.dump(data),t,t
            if not a.seed_via_api:
                conn.executemany("INSERT INTO projects(id,code,data,created_at,updated_at) VALUES(?,?,?,?,?)",projects())
                if schema_after >= 2:
                    from promaga import listing
                    listing.backfill(conn)
        service=Service(db)
        if a.seed_via_api:
            # Choose the first generated record as the project with 150 materials.
            for n, (_,_,data,_,_) in enumerate(projects()):
                seeded=service.request("POST","/api/projects",json.loads(data))["project"]
                if n==0:
                    target=seeded["id"]
        with c.connect(db) as conn:
            # 150 ordinary local project artifacts; one represents a larger drawing.
            conn.executemany("INSERT INTO materials(id,project_id,name,category,party,size,content,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ((f"{i:032x}",target,f"技术-{i:03d}.pdf","技术材料","party_b",len(raw if i==1 else raw[:4096]),raw if i==1 else raw[:4096],"2026-10-20T11:00:00.000Z") for i in range(1,151)))
    service=Service(db)
    with c.connect(db) as conn:
        projects_count = conn.execute("SELECT count(*) FROM projects").fetchone()[0]
        material_count = conn.execute("SELECT count(*) FROM materials WHERE project_id=?", (target,)).fetchone()[0]
        project_row = conn.execute("SELECT data FROM projects WHERE id=?", (target,)).fetchone()
        items_on_detail = len(json.loads(project_row["data"])["items"])
    if a.seed_only:
        if a.seed_via_api:
            p.error("--seed-only requires deterministic IDs; omit --seed-via-api")
        # SQLite backup produces a standalone durable fixture, without relying
        # on a WAL file or mutating another version's test input.
        with a.seed_only.open("xb"):
            pass
        with closing(sqlite3.connect(db)) as source, closing(sqlite3.connect(a.seed_only)) as dest:
            source.backup(dest)
        print(f"Created synthetic fixture: {a.seed_only.stat().st_size} bytes")
        raise SystemExit(0)
    def run_server():
        server=HTTPServer(("127.0.0.1",0),service)
        thread=Thread(target=server.serve_forever,args=(0.05,),daemon=True)
        thread.start()
        return server,thread
    server,thread=run_server()
    def call(path, data=None, method=None, return_body=False, select=None):
        headers={"X-Promaga":"1","Content-Type":"application/json"} if data is not None else {}
        uri=f"http://127.0.0.1:{server.server_port}"+path
        begin=perf_counter()
        with urlopen(Request(uri,data=json.dumps(data).encode() if data is not None else None,headers=headers,method=method),timeout=15) as r:
            body=r.read()
        if select is not None:
            rows=json.loads(body)[select]
            if not rows[:20]:
                raise ValueError(f"No visible rows for {select}")
        dt=(perf_counter()-begin)*1000
        return (dt,body if return_body else len(body))
    def obj(*args):
        return json.loads(call(*args,return_body=True)[1])
    def prep(kind):
        original=call("/api/samples/"+kind, return_body=True)[1]
        t=obj("/api/templates",{"name":"合成基准."+kind,"data":b64encode(original).decode()})["template"]
        bindings=t["bindings"] | {"手写备注":{"kind":"blank"},"授权签名":{"kind":"blank"}}
        obj(f"/api/templates/{t['id']}/bindings",{"bindings":bindings},"PUT")
        route=f"/api/projects/{target}/generate"
        generated=obj(route,{"template_id":t["id"]})["output"]
        download=f"/api/outputs/{generated['id']}/download"
        result=call(download,return_body=True)[1]
        assert hashlib.sha256(result).hexdigest()==generated["sha256"]
        return t["id"],download
    listed=obj("/api/projects"+a.list_query)
    assert listed.get("projects"), "project list is empty after seeding"
    wd, word_download=prep("docx")
    xl, excel_download=prep("xlsx")
    server.shutdown()
    server.server_close()
    thread.join()
    server,thread=run_server()
    def measure(path,data=None,*,n=None,select=None):
        first,_=call(path,data,select=select)
        pairs=[call(path,data,select=select) for _ in range(n or a.requests)]
        times=[dt for dt,size in pairs]
        sizes=[size for dt,size in pairs]
        return dict(first_ms=round(first,3),p50_ms=round(median(times),3),p95_ms=round(p95(times),3),bytes_min=min(sizes),bytes_max=max(sizes),requests=len(times))
    top=[r["id"] for r in listed["projects"][:20]]
    jobs = {
        "projects":measure("/api/projects"+a.list_query,select="projects"),
        "project_detail":measure(f"/api/projects/{target}"),
        "material_download":measure(f"/api/materials/{material}/download"),
        "docx_generate":measure(f"/api/projects/{target}/generate",{"template_id":wd},n=20),
        "xlsx_generate":measure(f"/api/projects/{target}/generate",{"template_id":xl},n=20),
        "docx_download":measure(word_download),
        "xlsx_download":measure(excel_download),
    }
    if a.extras:
        jobs.update(material_list=measure(f"/api/projects/{target}/materials?page_size=20"),
                    output_list=measure(f"/api/projects/{target}/outputs?page_size=20"))
    print(json.dumps({"lookup_first_20_ids_sha256":hashlib.sha256("".join(top).encode()).hexdigest(),"python":platform.python_version(),"sqlite":sqlite3.sqlite_version, "platform":platform.platform(),"projects":projects_count,"seed_via_app_write":a.seed_via_api,"returned_project_count":len(listed["projects"]),"items_on_detail":items_on_detail,"materials_on_detail":material_count,"db_bytes":db.stat().st_size,"schema_before":schema_before,"schema_after":schema_after,"initialize_ms":round(initialize_ms,3),"cache":"first＝首次计时调用，系统缓存未清；p50/p95随后顺序请求；列表另解析 JSON 并取前 20 条","tools":"loopback urllib via live HTTPServer","cases":jobs}, ensure_ascii=False,indent=2))
    server.shutdown()
    server.server_close()
    thread.join()
