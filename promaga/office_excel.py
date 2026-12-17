"""Render literal Promaga fields in transitional Open XML workbooks.

Only worksheets with changed cells and the necessary drawing/relationship
parts are serialized. Untouched package members stay byte-for-byte identical.
"""
import hashlib
import math
import posixpath as path
import re
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError

S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
T = "http://schemas.openxmlformats.org/package/2006/content-types"
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"
MARKER = re.compile(r"(?<!\{)\{\{[^\S\r\n]*([\w.-]{1,100})[^\S\r\n]*\}\}(?!\})")
CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
DRAWING_TYPE = "application/vnd.openxmlformats-officedocument.drawing+xml"


def _xml(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    # The package validator already disallows DTDs. Maintain the invariant
    # for direct calls to this adapter too, including UTF-16 input.
    if b"<!DOCTYPE" in data.replace(b"\0", b"").upper():
        raise ValueError("模板 XML 不支持文档类型声明")
    try:
        return minidom.parseString(data)
    except (ExpatError, LookupError) as exc:
        raise ValueError("无法读取 XLSX 部件中的 XML") from exc


def _need(parts, filename):
    if filename not in parts:
        raise ValueError("工作簿缺少必要的内部部件或关联关系")
    return parts[filename]


def _children(node, ns, local):
    return [n for n in node.childNodes if n.nodeType == Node.ELEMENT_NODE
            and n.namespaceURI == ns and n.localName == local]


def _first(node, ns, local):
    return next(iter(_children(node, ns, local)), None)


def _qname(owner, local):
    return f"{owner.prefix}:{local}" if owner.prefix else local


def _new(doc, ns, tag, attrs=None, text=None):
    el = doc.createElementNS(ns, tag)
    for name, value in (attrs or {}).items():
        el.setAttribute(name, str(value))
    if text is not None:
        el.appendChild(doc.createTextNode(str(text)))
    return el


def _text(node):
    return "".join(n.data for n in node.childNodes
                   if n.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))


def _set_text(node, value):
    for old in list(node.childNodes):
        if old.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
            node.removeChild(old)
    node.appendChild(node.ownerDocument.createTextNode(value))
    if value and value.strip() != value:
        node.setAttributeNS(XML, "xml:space", "preserve")


def _rels_of(part):
    return path.join(path.dirname(part), "_rels", path.basename(part) + ".rels")


def _resolve(source, target):
    if not target or "\\" in target or ":" in target or "?" in target or "#" in target:
        raise ValueError("工作簿关系目标无效")
    resolved = path.normpath(target.lstrip("/") if target.startswith("/")
                             else path.join(path.dirname(source), target))
    if resolved == ".." or resolved.startswith("../"):
        raise ValueError("工作簿关系目标超出归档范围")
    return resolved


def _relations(doc):
    return {r.getAttribute("Id"): r for r in _children(doc.documentElement, P, "Relationship")}


def _target(source, rel):
    if rel.getAttribute("TargetMode").casefold() == "external":
        raise ValueError("不支持外部工作簿关系")
    return _resolve(source, rel.getAttribute("Target"))


def _workbook(parts):
    wbpath = "xl/workbook.xml"
    book = _xml(_need(parts, wbpath))
    if book.documentElement.namespaceURI != S:
        raise ValueError("目前仅支持标准 Office 过渡式 XLSX 工作簿")
    relations = _relations(_xml(_need(parts, _rels_of(wbpath))))
    sheets = []
    container = _first(book.documentElement, S, "sheets")
    if container is not None:
        for sheet in _children(container, S, "sheet"):
            rel = relations.get(sheet.getAttributeNS(R, "id"))
            if rel is not None and rel.getAttribute("Type") == R + "/worksheet":
                sheets.append((sheet.getAttribute("name"), _target(wbpath, rel)))
    shared_rel = next((rel for rel in relations.values()
                       if rel.getAttribute("Type") == R + "/sharedStrings"), None)
    shared_path = _target(wbpath, shared_rel) if shared_rel is not None else "xl/sharedStrings.xml"
    shared = (_children(_xml(parts[shared_path]).documentElement, S, "si")
              if shared_path in parts else [])
    return wbpath, book, sheets, shared


def _visible_text(container):
    # Phonetic annotation text is not part of the displayed cell value.
    result = []
    for child in container.childNodes:
        if child.nodeType != Node.ELEMENT_NODE or child.namespaceURI != S:
            continue
        if child.localName == "t":
            result.append(child)
        elif child.localName == "r":
            result.extend(_children(child, S, "t"))
    return result


def _cell_text(cell, shared):
    if _first(cell, S, "f") is not None:
        return None, []
    mode = cell.getAttribute("t")
    if mode == "inlineStr":
        item = _first(cell, S, "is")
    elif mode == "s":
        v = _first(cell, S, "v")
        if v is None:
            return None, []
        index = _text(v).strip()
        if not re.fullmatch(r"[0-9]{1,10}", index) or int(index) >= len(shared):
            raise ValueError("共享字符串索引无效")
        item = shared[int(index)]
    elif mode == "str":
        v = _first(cell, S, "v")
        return (None, [v]) if v is not None else (None, [])
    else:
        return None, []
    return (item, _visible_text(item)) if item is not None else (None, [])


def _cells(doc):
    rows = _first(doc.documentElement, S, "sheetData")
    if rows is not None:
        for row in _children(rows, S, "row"):
            yield from _children(row, S, "c")


def scan(parts: dict[str, bytes]) -> list[dict]:
    _, _, sheets, shared = _workbook(parts)
    fields = []
    for name, filename in sheets:
        for cell in _cells(_xml(_need(parts, filename))):
            _, runs = _cell_text(cell, shared)
            location = name + "!" + cell.getAttribute("r")
            fields.extend({"key": m[1], "location": location}
                          for m in MARKER.finditer("".join(map(_text, runs))))
    return fields


def _replace_runs(runs, matches, values):
    # Work backwards over the original offsets. The replacement inherits the
    # first marker character's run; untouched wording retains its own runs.
    ends = []
    total = 0
    current = [_text(run) for run in runs]
    for text in current:
        total += len(text)
        ends.append(total)
    from bisect import bisect_right
    for match in reversed(matches):
        value = values.get(match[1])
        literal = "" if value is None else str(value)
        if any(ord(c) < 32 and c not in "\t\n\r" or 0xD800 <= ord(c) <= 0xDFFF
               or ord(c) in (0xFFFE, 0xFFFF) for c in literal):
            raise ValueError("字段含有 Office XML 不支持的字符")
        first = bisect_right(ends, match.start())
        last = bisect_right(ends, match.end() - 1)
        i = match.start() - (ends[first - 1] if first else 0)
        j = match.end() - (ends[last - 1] if last else 0)
        if first == last:
            current[first] = current[first][:i] + literal + current[first][j:]
        else:
            current[first] = current[first][:i] + literal
            for n in range(first + 1, last):
                current[n] = ""
            current[last] = current[last][j:]
    if sum(map(len, current)) > 32767:
        raise ValueError("填充后的 Excel 单元格超过 32,767 字符")
    for run, literal in zip(runs, current):
        if _text(run) != literal:
            _set_text(run, literal)


def _replace_content(cell, tag, value=None):
    for child in list(cell.childNodes):
        if child.nodeType == Node.ELEMENT_NODE and child.namespaceURI == S and child.localName in {"is", "v"}:
            cell.removeChild(child)
    return cell.insertBefore(_new(cell.ownerDocument, S, _qname(cell, tag), text=value),
                             _first(cell, S, "extLst"))


def _copy_rich(cell, item):
    new_item = _replace_content(cell, "is")
    doc = cell.ownerDocument
    for node in item.childNodes:
        if node.nodeType == Node.ELEMENT_NODE and node.namespaceURI == S and node.localName in {"r", "t"}:
            clone = doc.importNode(node, True)
            # Preserve declarations inherited from the source shared-string
            # part, where its prefixes need not match those of the worksheet.
            lineage = node.parentNode
            declarations = {}
            while lineage.nodeType == Node.ELEMENT_NODE:
                for name in lineage.attributes.keys():
                    if name == "xmlns" or name.startswith("xmlns:"):
                        declarations.setdefault(name, lineage.getAttribute(name))
                lineage = lineage.parentNode
            for name, value in declarations.items():
                if not clone.hasAttribute(name):
                    clone.setAttribute(name, value)
            new_item.appendChild(clone)
    return _visible_text(new_item)


def _fresh(parts, folder, stem, ext):
    counter = 0
    while True:
        suffix = str(counter) if counter else ""
        candidate = path.join(folder, stem + suffix + "." + ext)
        if candidate not in parts and _rels_of(candidate) not in parts:
            return candidate
        counter += 1


def _empty(ns, tag):
    return _xml(f'<{tag} xmlns="{ns}"/>')


def _with_relation(doc, from_part, to_part, kind):
    used = _relations(doc)
    i = 1
    while "rId" + str(i) in used:
        i += 1
    rid = "rId" + str(i)
    root = doc.documentElement
    root.appendChild(_new(doc, P, _qname(root, "Relationship"), {
        "Id": rid, "Type": R + "/" + kind,
        "Target": path.relpath(to_part, path.dirname(from_part)),
    }))
    return rid


def _set_override(ct, part, mime):
    root = ct.documentElement
    part_name = "/" + part
    if not any(n.getAttribute("PartName") == part_name for n in _children(root, T, "Override")):
        root.appendChild(_new(ct, T, _qname(root, "Override"),
                              {"PartName": part_name, "ContentType": mime}))


def _anchor(doc, row, column, rid, picture_id, width, height):
    # 200 × 64 px max, without upscaling, at 96 dpi. It floats over the
    # original grid so no row heights, borders or existing drawings change.
    if not isinstance(width, int) or not isinstance(height, int) or width < 1 or height < 1:
        raise ValueError("签名图像尺寸无效")
    scale = min(1, 200 / width, 64 / height)
    cx, cy = max(1, round(width * scale * 9525)), max(1, round(height * scale * 9525))
    snippet = f'''<xdr:oneCellAnchor xmlns:xdr="{XDR}" xmlns:a="{A}" xmlns:r="{R}">
      <xdr:from><xdr:col>{column}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
      <xdr:ext cx="{cx}" cy="{cy}"/>
      <xdr:pic>
        <xdr:nvPicPr><xdr:cNvPr id="{picture_id}" name="Promaga signature {picture_id}"/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>
        <xdr:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>
        <xdr:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>
      </xdr:pic><xdr:clientData/>
    </xdr:oneCellAnchor>'''
    doc.documentElement.appendChild(doc.importNode(_xml(snippet).documentElement, True))


def _drawing(parts, sheet, filename, images, media, ct):
    sheet_rels_path = _rels_of(filename)
    sheet_rels = _xml(parts[sheet_rels_path]) if sheet_rels_path in parts else _empty(P, "Relationships")
    sheet_root = sheet.documentElement
    existing = _children(sheet_root, S, "drawing")
    if len(existing) > 1:
        raise ValueError("此工作表包含多个绘图关系，无法安全放置签名")
    if existing:
        rel = _relations(sheet_rels).get(existing[0].getAttributeNS(R, "id"))
        if rel is None or rel.getAttribute("Type") != R + "/drawing":
            raise ValueError("此工作表的绘图关系不可用")
        drawing_path = _target(filename, rel)
        doc = _xml(_need(parts, drawing_path))
        if doc.documentElement.namespaceURI != XDR or doc.documentElement.localName != "wsDr":
            raise ValueError("不支持此工作表的现有绘图部件")
    else:
        drawing_path = _fresh(parts, "xl/drawings", "promagaDrawing", "xml")
        doc = _empty(XDR, "wsDr")
        _set_override(ct, drawing_path, DRAWING_TYPE)
        rid = _with_relation(sheet_rels, filename, drawing_path, "drawing")
        element = _new(sheet, S, _qname(sheet_root, "drawing"),
                       {"xmlns:r": R, "r:id": rid})
        after = {"legacyDrawing", "legacyDrawingHF", "picture", "oleObjects",
                 "controls", "webPublishItems", "tableParts", "extLst"}
        before = next((ch for ch in sheet_root.childNodes if ch.nodeType == Node.ELEMENT_NODE
                       and ch.namespaceURI == S and ch.localName in after), None)
        sheet_root.insertBefore(element, before)
        parts[sheet_rels_path] = sheet_rels.toxml(encoding="utf-8")
    relpath = _rels_of(drawing_path)
    rels = _xml(parts[relpath]) if relpath in parts else _empty(P, "Relationships")
    used = {int(n.getAttribute("id")) for n in doc.getElementsByTagNameNS(XDR, "cNvPr")
            if re.fullmatch(r"[0-9]{1,10}", n.getAttribute("id"))}
    # A numeric id not in use is preferable to incrementing a collaborator's id.
    picture = 1
    relation_ids = {}
    for cell_ref, image in images:
        column_text, row_text = CELL.fullmatch(cell_ref).groups()
        column = 0
        for char in column_text:
            column = 26 * column + ord(char) - ord("A") + 1
        row = int(row_text)
        if column > 16384 or row > 1048576:
            raise ValueError("签名单元格超出 Excel 工作表范围")
        image_key = hashlib.sha256(image["data"]).hexdigest()
        if image_key not in media:
            name = _fresh(parts, "xl/media", "promaga-" + image_key, "png")
            parts[name] = image["data"]
            _set_override(ct, name, "image/png")
            media[image_key] = name
        if image_key not in relation_ids:
            relation_ids[image_key] = _with_relation(rels, drawing_path, media[image_key], "image")
        while picture in used:
            picture += 1
        _anchor(doc, row - 1, column - 1, relation_ids[image_key], picture,
                image["width"], image["height"])
        picture += 1
    parts[drawing_path] = doc.toxml(encoding="utf-8")
    parts[relpath] = rels.toxml(encoding="utf-8")


def render(parts: dict[str, bytes], values: dict, signatures: dict) -> dict[str, bytes]:
    wbpath, book, sheets, shared = _workbook(parts)
    output = dict(parts)
    media = {}
    ct = None
    changed_workbook = False
    for name, filename in sheets:
        sheet = _xml(_need(parts, filename))
        images = []
        changed = False
        for cell in _cells(sheet):
            item, runs = _cell_text(cell, shared)
            text = "".join(map(_text, runs))
            matches = list(MARKER.finditer(text))
            if not matches:
                continue
            exact = len(matches) == 1 and matches[0].span() == (0, len(text))
            sig = [m[1] for m in matches if m[1] in signatures]
            value = values.get(matches[0][1]) if exact else None
            if sig:
                location = cell.getAttribute("r")
                if not exact or not CELL.fullmatch(location):
                    raise ValueError(f"签名标记须独占 Excel 单元格：{name}!{location}")
                images.append((location, signatures[sig[0]]))
                cell.removeAttribute("t")
                for local in ("is", "v"):
                    if (child := _first(cell, S, local)) is not None:
                        cell.removeChild(child)
            elif exact and value is None:
                cell.removeAttribute("t")
                for local in ("is", "v"):
                    if (child := _first(cell, S, local)) is not None:
                        cell.removeChild(child)
            elif exact and type(value) in {int, float}:
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError("不支持无穷大或非数值")
                cell.removeAttribute("t")
                _replace_content(cell, "v", str(value))
            else:
                if cell.getAttribute("t") == "s":
                    runs = _copy_rich(cell, item)
                elif cell.getAttribute("t") == "str":
                    inline = _replace_content(cell, "is")
                    runs = [inline.appendChild(_new(sheet, S, _qname(cell, "t"), text=text))]
                cell.setAttribute("t", "inlineStr")
                _replace_runs(runs, matches, values)
            changed = True
        if images:
            if ct is None:
                ct = _xml(_need(parts, "[Content_Types].xml"))
            _drawing(output, sheet, filename, images, media, ct)
        if changed:
            changed_workbook = True
            output[filename] = sheet.toxml(encoding="utf-8")
    if ct is not None:
        output["[Content_Types].xml"] = ct.toxml(encoding="utf-8")
    if changed_workbook:
        root = book.documentElement
        calc = _first(root, S, "calcPr")
        if calc is not None and calc.getAttribute("calcMode") != "manual":
            if calc.getAttribute("fullCalcOnLoad") not in {"1", "true"}:
                calc.setAttribute("fullCalcOnLoad", "1")
                output[wbpath] = book.toxml(encoding="utf-8")
        elif calc is None:
            after = {"oleSize", "customWorkbookViews", "pivotCaches", "smartTagPr",
                     "smartTagTypes", "webPublishing", "fileRecoveryPr",
                     "webPublishObjects", "extLst"}
            before = next((ch for ch in root.childNodes if ch.nodeType == Node.ELEMENT_NODE
                           and ch.namespaceURI == S and ch.localName in after), None)
            root.insertBefore(_new(book, S, _qname(root, "calcPr"), {"fullCalcOnLoad": "1"}), before)
            output[wbpath] = book.toxml(encoding="utf-8")
    return output
