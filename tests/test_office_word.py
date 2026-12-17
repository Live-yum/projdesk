import base64
import unittest
from xml.dom import minidom

from promaga import office_word as word


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGPQ8m3YAgADSAGs0b9OtQAAAABJRU5ErkJggg=="
)


def xml(tag, content):
    return f'<w:{tag} xmlns:w="{word.W}" xmlns:mc="urn:compat" xmlns:w14="urn:compat-w14" mc:Ignorable="w14">{content}</w:{tag}>'.encode()


def texts(raw):
    doc = minidom.parseString(raw)
    return [word._value(x) for x in doc.getElementsByTagNameNS(word.W, "t")]


class WordTests(unittest.TestCase):
    def test_split_markers_tables_headers_and_styles(self):
        body = '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>设备：{{设</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>备 名}}</w:t></w:r></w:p>'
        table = '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>编号：{{订</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>单号}} 尾</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
        parts = {
            "word/document.xml": xml("document", f"<w:body>{body}{table}</w:body>"),
            "word/header1.xml": xml("hdr", "<w:p><w:r><w:t>{{项目}}</w:t></w:r></w:p>"),
            "word/footer1.xml": xml("ftr", "<w:p><w:r><w:t>备注：{{手写}}</w:t></w:r></w:p>"),
            "word/styles.xml": b"untouched",
        }
        self.assertEqual(["订单号", "手写", "项目"], [item["key"] for item in word.scan(parts)])
        changed = word.render(parts, {"订单号": 'A<&"', "项目": "试点", "手写": None}, {})
        self.assertEqual(["编号：" + "A<&" + chr(34), " 尾"], texts(changed["word/document.xml"])[2:])
        self.assertEqual(["试点"], texts(changed["word/header1.xml"]))
        self.assertEqual(["备注："], texts(changed["word/footer1.xml"]))
        self.assertEqual(b"untouched", changed["word/styles.xml"])
        doc = minidom.parseString(changed["word/document.xml"])
        self.assertEqual(1, len(doc.getElementsByTagNameNS(word.W, "b")))
        self.assertEqual(2, len(doc.getElementsByTagNameNS(word.W, "i")))
        self.assertIn(b'xmlns:w14="urn:compat-w14"', changed["word/document.xml"])

    def test_images_and_linebreak_at_inline_positions(self):
        paragraph = "<w:p><w:r><w:t>A {{sign}} / {{note}} / {{sign}} Z</w:t></w:r></w:p>"
        name = "word/document.xml"
        header = "word/header1.xml"
        types = "[Content_Types].xml"
        parts = {name: xml("document", f"<w:body>{paragraph}</w:body>"),
                 header: xml("hdr", paragraph),
                 types: f'<Types xmlns="{word.CT}"/>'.encode()}
        result = word.render(parts, {"note": "行一\n行二"}, {"sign": {"data": PNG, "width": 1, "height": 1}})
        lines = texts(result[name])
        self.assertEqual("A  / 行一行二 /  Z", "".join(lines))
        for part in (name, header):
            doc = minidom.parseString(result[part])
            self.assertEqual(1, len(doc.getElementsByTagNameNS(word.W, "br")))
            drawings = doc.getElementsByTagNameNS(word.WP, "docPr")
            self.assertEqual(2, len(drawings))
            self.assertEqual(2, len({x.getAttribute("id") for x in drawings}))
            relpath = part.replace("word/", "word/_rels/") + ".rels"
            rels = minidom.parseString(result[relpath]).getElementsByTagNameNS(word.REL, "Relationship")
            self.assertEqual(1, len(rels))
            self.assertEqual(PNG, result["word/" + rels[0].getAttribute("Target")])
        overrides = minidom.parseString(result[types]).getElementsByTagNameNS(word.CT, "Override")
        self.assertEqual(2, len(overrides))
        self.assertTrue(all(x.getAttribute("ContentType") == "image/png" for x in overrides))

    def test_only_literal_markers_and_normal_text(self):
        original = xml("document", "<w:p><w:r><w:t>{{{a}}} {{ fn() }} {{b</w:t><w:br/><w:t>}} {{正常.字段-2}}</w:t></w:r></w:p>")
        parts = {"word/document.xml": original}
        self.assertEqual(["正常.字段-2"], [x["key"] for x in word.scan(parts)])
        self.assertEqual(parts, word.render(parts, {}, {}))
        with self.assertRaises(ValueError):
            word.render(parts, {"正常.字段-2": "字段\x01"}, {})
        with self.assertRaises(ValueError):
            word.scan({"word/document.xml": b"<!DOCTYPE document><document/>"})


if __name__ == "__main__":
    unittest.main()
