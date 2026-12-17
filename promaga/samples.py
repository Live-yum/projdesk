"""Small, SDK-independent synthetic Office fixtures also offered in the local UI."""
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from xml.sax.saxutils import escape

CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
OR = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
MT = "application/vnd.openxmlformats-officedocument."

def package(parts):
    with BytesIO() as buf:
        with ZipFile(buf, "w", ZIP_DEFLATED) as z:
            for n, value in parts.items():
                z.writestr(n, value)
        return buf.getvalue()

def _head(main, more=""):
    if main.startswith("word/"):
        mime = MT + "wordprocessingml.document.main+xml"
    else:
        mime = MT + "spreadsheetml.sheet.main+xml"
    return {
        "[Content_Types].xml": f'<Types xmlns="{CT}"><Default Extension="rels" ContentType="{MT}package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/{main}" ContentType="{mime}"/>{more}</Types>',
        "_rels/.rels": f'<Relationships xmlns="{PR}"><Relationship Id="rId1" Type="{OR}/officeDocument" Target="{main}"/></Relationships>',
    }

def make_sample(kind):
    if kind == "docx":
        main = "word/document.xml"
        parts = _head(main)
        rows = ["项目交付单 · 示例", "项目名称：{{项目名称}}", "项目编号：{{项目编号}}",
                "甲方：{{甲方}}", "乙方：{{乙方}}", "日期：{{项目日期}}", "合同金额：{{项目金额}}",
                "设备：{{设备明细}}", "服务：{{服务明细}}", "补充说明：{{手写备注}}",
                "签名图：{{授权签名}}"]
        para = lambda s: f'<w:p><w:r><w:t xml:space="preserve">{escape(s)}</w:t></w:r></w:p>'
        parts[main] = f'<w:document xmlns:w="{W}"><w:body>{"".join(map(para, rows))}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>'
    elif kind == "xlsx":
        main = "xl/workbook.xml"
        parts = _head(main, f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{MT}spreadsheetml.worksheet+xml"/>')
        parts[main] = f'<workbook xmlns="{X}" xmlns:r="{OR}"><sheets><sheet name="项目报价" sheetId="1" r:id="rId1"/></sheets><calcPr calcMode="auto"/></workbook>'
        parts["xl/_rels/workbook.xml.rels"] = f'<Relationships xmlns="{PR}"><Relationship Id="rId1" Type="{OR}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        rows = [("项目名称", "{{项目名称}}"), ("项目编号", "{{项目编号}}"), ("甲方", "{{甲方}}"),
                ("乙方", "{{乙方}}"), ("设备总额", "{{设备总额}}"), ("服务总额", "{{服务总额}}"),
                ("合计（公式）", None), ("手写备注", "{{手写备注}}"), ("签名图", "{{授权签名}}")]
        def cell(ref, value):
            return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
        content = ""
        for i, (label, value) in enumerate(rows, 1):
            right = cell(f"B{i}", value) if value is not None else '<c r="B7"><f>SUM(B5:B6)</f><v>0</v></c>'
            content += f'<row r="{i}"' + (' ht="54" customHeight="1"' if i == 9 else '') + f'>{cell(f"A{i}", label)}{right}</row>'
        parts["xl/worksheets/sheet1.xml"] = f'<worksheet xmlns="{X}"><cols><col min="1" max="1" width="21" customWidth="1"/><col min="2" max="2" width="35" customWidth="1"/></cols><sheetData>{content}</sheetData></worksheet>'
    else:
        raise ValueError("仅有 .docx 和 .xlsx 示范模板。")
    return package(parts)
