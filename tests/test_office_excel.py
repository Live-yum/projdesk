import base64
import unittest
from xml.etree import ElementTree as ET

from promaga import office_excel as excel

S, R, P, T, XDR, A = (excel.S, excel.R, excel.P, excel.T, excel.XDR, excel.A)
ROOT = f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="报价" r:id="rId1"/><sheet name="保留页" r:id="rId2"/></sheets></workbook>'
N = {"s": S, "r": R, "p": P, "t": T, "xdr": XDR, "a": A}
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+kjdoAAAAASUVORK5CYII=")


def fixtures(has_drawing=False):
    drawing = '<drawing r:id="rId1"/>' if has_drawing else ""
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{T}"/>',
        "xl/workbook.xml": ROOT,
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{P}">'
            f'<Relationship Id="rId1" Type="{R}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{R}/worksheet" Target="worksheets/sheet2.xml"/>'
            f'<Relationship Id="rId3" Type="{R}/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>"
        ),
        "xl/sharedStrings.xml": (f'<sst xmlns="{S}"><si><r><rPr><b/></rPr>'
                                 '<t>抬头 {{ 项</t></r><r><rPr><i/></rPr>'
                                 '<t>目名 }} 收尾</t></r></si></sst>'),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{S}" xmlns:r="{R}"><sheetData><row r="1">'
            '<c r="A1" s="1" t="s"><v>0</v></c>'
            '<c r="B1" s="2" t="inlineStr"><is><t>{{ 金额 }}</t></is></c>'
            '<c r="C1" s="3" t="inlineStr"><is><t>{{ 手写 }}</t></is></c>'
            '<c r="D1" s="4" t="inlineStr"><is><t>{{ 签名 }}</t></is></c>'
            '<c r="E1" s="5" t="inlineStr"><is><t>{{ 说明 }}</t></is></c>'
            '<c r="F1" s="6"><f>B1*2</f><v>0</v></c>'
            f'</row></sheetData>{drawing}<extLst/></worksheet>'
        ),
        "xl/worksheets/sheet2.xml": f'<worksheet xmlns="{S}"><sheetData/></worksheet>',
    }
    if has_drawing:
        parts.update({
            "xl/charts/chart1.xml": b"<untouched/>",
            "xl/worksheets/_rels/sheet1.xml.rels": (
                f'<Relationships xmlns="{P}"><Relationship Id="rId1" Type="{R}/drawing" '
                'Target="../drawings/drawing1.xml"/></Relationships>'
            ),
            "xl/drawings/drawing1.xml": (
                f'<xdr:wsDr xmlns:xdr="{XDR}"><xdr:twoCellAnchor><xdr:graphicFrame>'
                '<xdr:nvGraphicFramePr><xdr:cNvPr id="1" name="Existing chart"/>'
                '</xdr:nvGraphicFramePr></xdr:graphicFrame></xdr:twoCellAnchor></xdr:wsDr>'
            ),
            "xl/drawings/_rels/drawing1.xml.rels": (
                f'<Relationships xmlns="{P}"><Relationship Id="rId1" Type="{R}/chart" '
                'Target="../charts/chart1.xml"/></Relationships>'
            ),
        })
    return {k: v.encode("utf-8") if isinstance(v, str) else v for k, v in parts.items()}


class ExcelTest(unittest.TestCase):
    def setUp(self):
        self.values = {"项目名": "甲方 < 合同", "金额": 123.75, "手写": None, "说明": "=2+2"}
        self.png = {"data": PNG, "width": 800, "height": 80}

    def test_scan_render_without_mutating_source_or_adjacent_style(self):
        parts = fixtures()
        self.assertEqual(excel.scan(parts), [
            {"key": key, "location": "报价!" + loc}
            for key, loc in zip(("项目名", "金额", "手写", "签名", "说明"), ("A1", "B1", "C1", "D1", "E1"))])
        result = excel.render(parts, self.values, {})
        self.assertEqual(result["xl/sharedStrings.xml"], parts["xl/sharedStrings.xml"])
        self.assertEqual(result["xl/worksheets/sheet2.xml"], parts["xl/worksheets/sheet2.xml"])
        self.assertEqual(result["[Content_Types].xml"], parts["[Content_Types].xml"])
        sheet = ET.fromstring(result["xl/worksheets/sheet1.xml"])
        cells = {c.get("r"): c for c in sheet.findall(".//s:c", N)}
        rich = cells["A1"].findall("s:is/s:r", N)
        self.assertEqual([r.find("s:t", N).text for r in rich], ["抬头 甲方 < 合同", " 收尾"])
        self.assertIsNotNone(rich[0].find("s:rPr/s:b", N))
        self.assertIsNotNone(rich[1].find("s:rPr/s:i", N))
        self.assertEqual(cells["B1"].find("s:v", N).text, "123.75")
        self.assertIsNone(cells["B1"].get("t"))
        self.assertEqual(cells["B1"].get("s"), "2")
        self.assertEqual(cells["C1"].get("s"), "3")
        self.assertEqual(list(cells["C1"]), [])
        self.assertEqual(cells["E1"].get("t"), "inlineStr")
        self.assertEqual(cells["E1"].find("s:is/s:t", N).text, "=2+2")
        self.assertEqual(cells["F1"].find("s:f", N).text, "B1*2")
        self.assertEqual(ET.fromstring(result["xl/workbook.xml"]).find("s:calcPr", N).get("fullCalcOnLoad"), "1")

    def test_signature_adds_drawing_before_extension_and_limits_size(self):
        result = excel.render(fixtures(), self.values, {"签名": self.png})
        sheet = ET.fromstring(result["xl/worksheets/sheet1.xml"])
        self.assertEqual([e.tag.split("}")[-1] for e in sheet][-2:], ["drawing", "extLst"])
        d = ET.fromstring(result["xl/drawings/promagaDrawing.xml"])
        anchor = d.find("xdr:oneCellAnchor", N)
        self.assertEqual(anchor.find("xdr:from/xdr:col", N).text, "3")
        self.assertEqual(anchor.find("xdr:from/xdr:row", N).text, "0")
        self.assertEqual(anchor.find("xdr:ext", N).attrib, {"cx": "1905000", "cy": "190500"})
        media, = [k for k in result if k.startswith("xl/media/")]
        self.assertEqual(result[media], PNG)
        overrides = ET.fromstring(result["[Content_Types].xml"])
        self.assertEqual({e.get("ContentType") for e in overrides}, {"image/png", excel.DRAWING_TYPE})

    def test_signature_appends_to_existing_chart_drawing(self):
        original = fixtures(has_drawing=True)
        result = excel.render(original, self.values, {"签名": self.png})
        self.assertEqual(result["xl/charts/chart1.xml"], original["xl/charts/chart1.xml"])
        self.assertEqual(result["xl/worksheets/_rels/sheet1.xml.rels"], original["xl/worksheets/_rels/sheet1.xml.rels"])
        drawing = ET.fromstring(result["xl/drawings/drawing1.xml"])
        self.assertEqual([d.tag.rsplit("}", 1)[-1] for d in drawing], ["twoCellAnchor", "oneCellAnchor"])
        self.assertEqual(drawing.find("xdr:oneCellAnchor/xdr:pic/xdr:nvPicPr/xdr:cNvPr", N).get("id"), "2")
        rels = ET.fromstring(result["xl/drawings/_rels/drawing1.xml.rels"])
        self.assertEqual([e.get("Type") for e in rels], [R + "/chart", R + "/image"])

    def test_mixed_signature_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "签名标记须独占"):
            excel.render(fixtures(), self.values, {"项目名": self.png})


if __name__ == "__main__":
    unittest.main()
