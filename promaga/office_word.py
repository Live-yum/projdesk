"""Small, non-evaluating renderer for ordinary Word OOXML templates."""
from __future__ import annotations

import re
from bisect import bisect_right
from pathlib import PurePosixPath
from uuid import uuid4
from xml.dom import Node, minidom

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XML = "http://www.w3.org/XML/1998/namespace"
MARKER = re.compile(r"(?<!\{)\{\{[^\S\r\n]*([\w.-]{1,100})[^\S\r\n]*\}\}(?!\})")
WORD_PART = re.compile(r"word/(?:document|header[^/]*|footer[^/]*)\.xml\Z")
# These elements interrupt normal text or begin an independent Word paragraph.
BARRIER = {"p", "br", "cr", "tab", "drawing", "pict", "object", "fldChar",
           "instrText", "del", "delText", "moveFrom", "fldSimple", "sym"}


def _parse(raw: bytes):
    # Reject document type declarations before parsing. Removing zero bytes
    # covers encoded UTF-16/32 delimiters as well.
    if b"<!DOCTYPE" in raw.replace(b"\0", b"").upper():
        raise ValueError("Word XML must not contain a document type")
    try:
        return minidom.parseString(raw)
    except Exception as exc:
        raise ValueError("Invalid Word package XML") from exc


def _paragraphs(doc):
    return doc.getElementsByTagNameNS(W, "p")


def _segments(paragraph):
    current = []
    todo = list(reversed(paragraph.childNodes))
    while todo:
        child = todo.pop()
        if child.nodeType != Node.ELEMENT_NODE:
            continue
        if child.namespaceURI == W:
            if child.localName in BARRIER:
                if current:
                    yield current
                    current = []
                continue
            if child.localName == "t":
                current.append(child)
                continue
        todo.extend(reversed(child.childNodes))
    if current:
        yield current


def _value(element):
    return "".join(n.data for n in element.childNodes
                   if n.nodeType in {Node.TEXT_NODE, Node.CDATA_SECTION_NODE})


def _assign(element, text):
    for child in list(element.childNodes):
        element.removeChild(child).unlink()
    if text:
        if any(ord(c) < 32 and c not in "\t\r\n" or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in {0xFFFE, 0xFFFF} for c in text):
            raise ValueError("Word text contains invalid XML characters")
        element.appendChild(element.ownerDocument.createTextNode(text))
        if text != text.strip():
            element.setAttributeNS(XML, "xml:space", "preserve")


def _tag(doc, ref, ns, local):
    return doc.createElementNS(ns, f"{ref.prefix}:{local}" if ref.prefix else local)


def _following(anchor, new):
    parent = anchor.parentNode
    parent.insertBefore(new, anchor.nextSibling)


def scan(parts: dict[str, bytes]) -> list[dict]:
    """Report occurrences in body, table cells, headers and footers."""
    found = []
    for name in sorted(n for n in parts if WORD_PART.fullmatch(n)):
        doc = _parse(parts[name])
        for index, para in enumerate(_paragraphs(doc), 1):
            for segment in _segments(para):
                text = "".join(_value(t) for t in segment)
                for m in MARKER.finditer(text):
                    found.append({"key": m[1], "location": f"{name} / ¶{index}"})
        doc.unlink()
    return found


def _patch_segment(nodes, values, signature_for):
    indexed = []
    chunks = []
    offset = 0
    for t in nodes:
        s = _value(t)
        if s:
            chunks.append(s)
            indexed.append((offset, offset + len(s), t))
            offset += len(s)
    ends = [end for _, end, _ in indexed]
    matches = list(MARKER.finditer("".join(chunks)))
    changed = False
    for match in reversed(matches):
        key = match[1]
        if key not in values and not signature_for.has(key):
            continue
        left = bisect_right(ends, match.start())
        right = bisect_right(ends, match.end() - 1)
        lstart, _, left_node = indexed[left]
        rstart, _, right_node = indexed[right]
        before = _value(left_node)[:match.start() - lstart]
        after = _value(right_node)[match.end() - rstart:]
        for _, _, t in indexed[left + 1:right + 1]:
            _assign(t, "")
        content = values.get(key)
        lines = ("" if content is None else str(content)).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        signature = signature_for.make(key) if signature_for.has(key) else None
        if signature is None and len(lines) == 1:
            _assign(left_node, before + lines[0] + (after if left == right else ""))
        else:
            _assign(left_node, before + ("" if signature is not None else lines[0]))
            anchor = left_node
            doc = anchor.ownerDocument
            if signature is not None:
                _following(anchor, signature)
                anchor = signature
            else:
                for line in lines[1:]:
                    br = _tag(doc, left_node, W, "br")
                    _following(anchor, br)
                    t = _tag(doc, left_node, W, "t")
                    _assign(t, line)
                    _following(br, t)
                    anchor = t
            if left == right and after:
                t = _tag(doc, left_node, W, "t")
                _assign(t, after)
                _following(anchor, t)
        if left != right:
            _assign(right_node, after)
        changed = True
    return changed


class _SignaturePart:
    def __init__(self, part, doc, parts, images, content_types):
        self.part = part
        self.doc = doc
        self.parts = parts
        self.images = images
        self.content_types = content_types
        self.relpath = str(PurePosixPath(part).parent / "_rels" / (PurePosixPath(part).name + ".rels"))
        self.relationships = None
        self.identifiers = set()
        self.image_rels = {}
        self.doc_pr_ids = {x.getAttribute("id") for x in doc.getElementsByTagNameNS(WP, "docPr")}
        self.next_draw = 1

    def has(self, key):
        return key in self.images

    def make(self, key):
        if key not in self.image_rels:
            self.image_rels[key] = self._image_rel(key)
        rid, cx, cy = self.image_rels[key]
        while str(self.next_draw) in self.doc_pr_ids:
            self.next_draw += 1
        drawid = self.next_draw
        self.next_draw += 1
        xml = f"""<w:drawing xmlns:w="{W}" xmlns:wp="{WP}" xmlns:a="{A}" xmlns:pic="{PIC}" xmlns:r="{R}">
<wp:inline distT="0" distB="0" distL="0" distR="0">
<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{drawid}" name="Signature {drawid}"/>
<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
<a:graphic><a:graphicData uri="{PIC}"><pic:pic>
<pic:nvPicPr><pic:cNvPr id="0" name="Signature"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>
</wp:inline></w:drawing>"""
        drawing_doc = _parse(xml.encode())
        node = self.doc.importNode(drawing_doc.documentElement, True)
        drawing_doc.unlink()
        return node

    def _image_rel(self, key):
        image = self.images[key]
        width, height = image["width"], image["height"]
        if not isinstance(width, int) or not isinstance(height, int) or not (width > 0 and height > 0):
            raise ValueError("Invalid signature size")
        scale = min(9525, 1_371_600 / width, 457_200 / height)  # max 1.5 by 0.5 in
        cx, cy = max(1, round(width * scale)), max(1, round(height * scale))
        if self.relationships is None:
            self.relationships = (_parse(self.parts[self.relpath]) if self.relpath in self.parts
                                  else _parse(f'<Relationships xmlns="{REL}"/>'.encode()))
            self.identifiers = {e.getAttribute("Id") for e in
                                self.relationships.getElementsByTagNameNS(REL, "Relationship")}
        while True:
            nonce = uuid4().hex
            rid = f"rPromaga{nonce}"
            target = f"media/promaga-signature-{nonce}.png"
            name = f"word/{target}"
            if rid not in self.identifiers and name not in self.parts:
                break
        self.identifiers.add(rid)
        self.parts[name] = image["data"]
        rroot = self.relationships.documentElement
        relation = _tag(self.relationships, rroot, REL, "Relationship")
        relation.setAttribute("Id", rid)
        relation.setAttribute("Type", f"{R}/image")
        relation.setAttribute("Target", target)
        rroot.appendChild(relation)
        self.content_types.add(name)
        return rid, cx, cy

    def save(self):
        if self.relationships is not None:
            self.parts[self.relpath] = self.relationships.toxml(encoding="UTF-8")
            self.relationships.unlink()


class _ContentTypes:
    def __init__(self, parts):
        self.parts = parts
        self.doc = None

    def add(self, path):
        if self.doc is None:
            if "[Content_Types].xml" not in self.parts:
                raise ValueError("Missing Word package content types")
            self.doc = _parse(self.parts["[Content_Types].xml"])
        root = self.doc.documentElement
        child = _tag(self.doc, root, CT, "Override")
        child.setAttribute("PartName", f"/{path}")
        child.setAttribute("ContentType", "image/png")
        root.appendChild(child)

    def save(self):
        if self.doc is not None:
            self.parts["[Content_Types].xml"] = self.doc.toxml(encoding="UTF-8")
            self.doc.unlink()


def render(parts: dict[str, bytes], values: dict[str, str | int | float | None],
           signatures: dict[str, dict]) -> dict[str, bytes]:
    """Replace literal fields; an explicit None removes the marker."""
    result = parts.copy()
    types = _ContentTypes(result)
    for part in (name for name in parts if WORD_PART.fullmatch(name)):
        doc = _parse(parts[part])
        images = _SignaturePart(part, doc, result, signatures, types)
        changed = False
        for para in _paragraphs(doc):
            for segment in _segments(para):
                changed = _patch_segment(segment, values, images) or changed
        if changed:
            result[part] = doc.toxml(encoding="UTF-8")
        images.save()
        doc.unlink()
    types.save()
    return result
