"""Defensive static delivery checks without a Node toolchain."""
from gzip import compress, decompress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import re
import unittest

from promaga.server import HTTPServer

class UIArtifacts(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.server = HTTPServer(("127.0.0.1",0),None,self.root)
        t = Thread(target=self.server.serve_forever, args=(0.03,), daemon=True)
        t.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def test_html_has_unique_config_provider_nonce_and_strict_script_policy(self):
        (self.root/"index.html").write_text('<meta name="promaga-style-nonce" content="PROMAGA_STYLE_NONCE">')
        nonces = []
        for _ in range(2):
            with urlopen(self.url+"/", timeout=3) as response:
                html = response.read().decode()
                nonce = re.search(r'content="([^"]+)"',html).group(1)
                self.assertNotEqual(nonce,"PROMAGA_STYLE_NONCE")
                nonces.append(nonce)
                csp = response.headers["Content-Security-Policy"]
                self.assertIn(f"style-src 'self' 'nonce-{nonce}'",csp)
                self.assertIn("script-src 'self';",csp)
                self.assertNotIn("'unsafe-eval'",csp)
                self.assertIn("connect-src 'self';",csp)
        self.assertNotEqual(*nonces)

    def test_asset_mime_and_clear_missing_build(self):
        with self.assertRaises(HTTPError) as e:
            urlopen(self.url+"/", timeout=3)
        self.assertEqual(e.exception.code,503)
        self.assertIn(b"npm run build",e.exception.read())
        (self.root/"assets").mkdir()
        (self.root/"assets"/"index-Mock2.js").write_text("export const demo = 1;")
        with urlopen(self.url+"/ui/assets/index-Mock2.js", timeout=3) as response:
            self.assertEqual(response.headers.get_content_type(),"text/javascript")
            self.assertEqual(response.read(),b"export const demo = 1;")
        packed = compress(b"export const demo = 1;")
        (self.root/"assets"/"index-Mock2.js.gz").write_bytes(packed)
        request = Request(self.url+"/ui/assets/index-Mock2.js", headers={"Accept-Encoding":"br, gzip"})
        with urlopen(request, timeout=3) as response:
            self.assertEqual(response.headers["Vary"],"Accept-Encoding")
            self.assertEqual(response.headers["Content-Encoding"],"gzip")
            self.assertEqual(decompress(response.read()),b"export const demo = 1;")
        request = Request(self.url+"/ui/assets/index-Mock2.js", headers={"Accept-Encoding":"gzip;q=0"})
        with urlopen(request, timeout=3) as response:
            self.assertIsNone(response.headers["Content-Encoding"])
            self.assertEqual(response.read(),b"export const demo = 1;")
        with self.assertRaises(HTTPError) as e:
            urlopen(self.url+"/ui/assets/absent.css", timeout=3)
        self.assertEqual(e.exception.code,404)
