"""Exercise the running container, with only synthetic documents and inputs."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from json import dumps, loads
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen
from zipfile import ZipFile

BASE="http://127.0.0.1:8765"
STATE=Path("/tmp/promaga-container-smoke.json")

def request(path, body=None, method=None):
    headers={"X-Promaga":"1","Content-Type":"application/json"} if body is not None else {}
    data=dumps(body).encode() if body is not None else None
    with urlopen(Request(BASE+path, data=data, headers=headers,method=method),timeout=12) as req:
        raw=req.read()
        return loads(raw) if req.headers.get_content_type()=="application/json" else raw

assert request("/healthz")=={"ok":True}
html = request("/")
assert b"Promaga" in html and b'vue@3.5.47;ant-design-vue@4.2.6' in html
assets = re.findall(rb'["\'](/ui/assets/[A-Za-z0-9_-]+\.(?:js|css))["\']', html)
assert assets and any(path.endswith(b".js") for path in assets)
assert all(request(path.decode("ascii")) for path in assets)
if sys.argv[1]=="create":
    project=request("/api/projects",{"name":"Container acceptance", "code":"CI-01","party_a":"Synthetic Buyer","party_b":"Synthetic Vendor"})["project"]
    encoded=b64encode(request("/api/samples/docx")).decode()
    template=request("/api/templates", {"name":"example.docx","data":encoded})["template"]
    bindings=template["bindings"] | {"手写备注":{"kind":"blank"},"授权签名":{"kind":"blank"}}
    request("/api/templates/"+template["id"]+"/bindings",{"bindings":bindings}, "PUT")
    out=request("/api/projects/"+project["id"]+"/generate", {"template_id":template["id"]})["output"]
    data=request("/api/outputs/"+out["id"]+"/download")
    assert sha256(data).hexdigest()==out["sha256"]
    with ZipFile(BytesIO(data)) as archive:
        assert b"Synthetic Buyer" in archive.read("word/document.xml")
    STATE.write_text(dumps({"project":project["id"],"output":out["id"],"sha256":out["sha256"]}))
else:
    saved=loads(STATE.read_text())
    current=request("/api/projects/"+saved["project"])["project"]
    assert [r["id"] for r in current["outputs"]]==[saved["output"]]
    assert sha256(request("/api/outputs/"+saved["output"]+"/download")).hexdigest()==saved["sha256"]
    STATE.unlink()
