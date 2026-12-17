"""Bounded input and output for the local OOXML template pipeline."""

import io
import re
import stat
import struct
import unicodedata
import zipfile
import zlib
from xml.parsers import expat

MIB = 1024 * 1024
OFFICE_BYTES = 12 * MIB
ENTRY_BYTES = 24 * MIB
EXPANDED_BYTES = 64 * MIB
ENTRY_COUNT = 1000
PNG_BYTES = 2 * MIB
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
OFFICE_MAIN = {
    "docx": ("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
    "xlsx": ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
}
ACTIVE_REL = frozenset({
    "afchunk", "altchunk", "attachedtemplate", "connection", "connections",
    "control", "ctrlprop", "externallink", "externallinkpath", "oleobject",
    "package", "querytable", "vbaproject", "vbaprojectsignature",
})
ACTIVE_FORMULA = re.compile(
    r"(?i)(?<![a-z0-9_.])(?:_xlfn\.|_xlws\.)?(?:WEBSERVICE|RTD|STOCKHISTORY|IMAGE|PY)\s*\("
)
ACTIVE_WORD = re.compile(r"(?i)^\s*(?:DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|LINK|DATABASE|IMPORT|RD)\b")
FORMULA_STRING = re.compile(r'"(?:[^"]|"")*"')


def _part_name(name):
    path = name.rstrip("/").split("/")
    if (
        not name or len(name) > 350 or name[0] == "/" or "\\" in name or ":" in name
        or any(ord(x) < 32 or ord(x) == 127 for x in name)
        or any(x in {"", ".", ".."} for x in path)
    ):
        raise ValueError("模板档案包含不支持的文件路径。")
    return unicodedata.normalize("NFC", "/".join(path)).casefold()


def _active_part(name):
    parts = name.split("/")
    return (
        any(x in {"activex", "embeddings", "externallinks", "querytables", "macrosheets", "webextensions"} for x in parts)
        or parts[-1] in {"connections.xml", "vbadata.xml"}
        or any(x.startswith("vbaproject") for x in parts)
        or name.endswith(".vba")
        or (name.endswith(".bin") and not (len(parts) == 3 and parts[0] in {"word", "xl"} and parts[1] == "printersettings"))
    )


def _xml(name, data, main):
    parser = expat.ParserCreate(namespace_separator=" ")
    local = lambda token: token.rsplit(" ", 1)[-1]
    count = 0
    depth = 0
    formula_depth = None
    formula = []
    main_matches = []

    def reject_declarations(*_):
        raise ValueError("模板 XML 不支持 DTD 或实体声明。")

    def start(tag, attributes):
        nonlocal depth, count, formula_depth
        depth += 1
        count += 1
        if depth > 180 or count > 750_000:
            raise ValueError("模板 XML 结构过大或嵌套过深。")
        tag = local(tag)
        attrs = attributes
        if name == "[content_types].xml" and tag in {"Override", "Default"}:
            mime = attrs.get("ContentType", "").casefold()
            if any(part in mime for part in ("macroenabled", "macrosheet", "activex", "oleobject", "vbaproject", "externallink")):
                raise ValueError("不支持包含宏、嵌入对象或外部链接的模板。")
            if attrs.get("PartName") == "/" + main[0]:
                main_matches.append(mime)
        if name.endswith(".rels") and tag == "Relationship":
            if attrs.get("TargetMode", "").strip().casefold() == "external":
                raise ValueError("模板含外部链接，请从 Office 移除外部链接后再上传。")
            if attrs.get("Type", "").rsplit("/", 1)[-1].casefold() in ACTIVE_REL:
                raise ValueError("模板含外部数据连接、宏或嵌入对象。")
            target = attrs.get("Target", "").strip()
            if not target or target.startswith("//") or ":" in target or "\\" in target:
                raise ValueError("模板包含无法安全识别的关联路径。")
        if name.startswith("xl/") and tag in {"f", "calculatedColumnFormula", "totalsRowFormula"} and formula_depth is None:
            formula_depth = depth
            formula.clear()
        if name.startswith("word/") and tag in {"object", "altChunk", "control"}:
            raise ValueError("Word 模板含嵌入对象或外部内容。")
        if name.startswith("word/") and tag == "fldSimple" and any(
            local(k) == "instr" and ACTIVE_WORD.search(value) for k, value in attrs.items()
        ):
            raise ValueError("Word 模板含外部数据域，请转成普通文字。")
        if name.startswith("word/") and tag == "instrText" and formula_depth is None:
            formula_depth = depth
            formula.clear()

    formula_size = 0

    def char(data):
        nonlocal formula_size
        if formula_depth is not None:
            formula_size += len(data)
            if formula_size > 20000:
                raise ValueError("模板中的公式或域代码过长。")
            formula.append(data)

    def end(tag):
        nonlocal depth, formula_depth, formula_size
        if depth == formula_depth:
            value = "".join(formula)
            if name.startswith("xl/"):
                tokens = FORMULA_STRING.sub('""', value)
                if ACTIVE_FORMULA.search(tokens) or re.search(r"\[\d{1,6}\][^!]{0,128}!", tokens):
                    raise ValueError("Excel 模板含外部数据公式，请改用本地公式。")
            elif ACTIVE_WORD.search(value):
                raise ValueError("Word 模板含外部数据域，请转成普通文字。")
            formula.clear()
            formula_depth = None
            formula_size = 0
        depth -= 1

    parser.StartDoctypeDeclHandler = reject_declarations
    parser.EntityDeclHandler = reject_declarations
    parser.ExternalEntityRefHandler = reject_declarations
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = char
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, LookupError) as exc:
        raise ValueError("模板包含无法读取的 XML。") from exc
    if name == "[content_types].xml" and main_matches != [main[1]]:
        raise ValueError("文件内容与选用的 Word / Excel 模板格式不一致。")


def read_office(data: bytes, kind: str) -> dict[str, bytes]:
    """Return verified ZIP members without extracting or executing any of them."""
    if kind not in OFFICE_MAIN:
        raise ValueError("仅支持 .docx 和 .xlsx 模板。")
    if not data or len(data) > OFFICE_BYTES:
        raise ValueError("模板必须是非空文件，且不得超过 12 MiB。")
    if not data.startswith(b"PK\x03\x04"):
        raise ValueError("请选择未加密的标准 .docx 或 .xlsx 文件。")
    main = OFFICE_MAIN[kind]
    result = {}
    total = 0
    names = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > ENTRY_COUNT:
                raise ValueError("模板包含超过 1,000 个内部文件。")
            for info in entries:
                name = info.filename
                normalized = _part_name(info.orig_filename)
                if name != info.orig_filename or normalized in names:
                    raise ValueError("模板档案包含重复或不支持的文件路径。")
                names.add(normalized)
                if info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError("模板不得包含加密文件或文件链接。")
                if info.is_dir():
                    if info.file_size:
                        raise ValueError("模板包含不支持的非空目录项。")
                    continue
                if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    raise ValueError("模板包含不支持的 ZIP 压缩格式。")
                if _active_part(normalized):
                    raise ValueError("模板含宏、嵌入控件或外部数据组件。请另存无宏的干净模板。")
                remaining = min(ENTRY_BYTES, EXPANDED_BYTES - total)
                if info.file_size > remaining:
                    raise ValueError("模板解压后超过 64 MiB，或单项超过 24 MiB。")
                with archive.open(info) as member:
                    payload = member.read(remaining + 1)
                if len(payload) != info.file_size or len(payload) > remaining:
                    raise ValueError("模板内部文件大小与声明不一致。")
                total += len(payload)
                if normalized.endswith((".xml", ".rels", ".vml")):
                    _xml(normalized, payload, main)
                result[name] = payload
    except (zipfile.BadZipFile, EOFError, OSError, zlib.error, RuntimeError, NotImplementedError) as exc:
        raise ValueError("无法读取 Office 模板，文件可能不完整、损坏或已加密。") from exc
    if not {"[Content_Types].xml", "_rels/.rels", main[0]} <= result.keys():
        raise ValueError("模板缺少标准 Office 文件组件。")
    return result


def write_office(parts: dict[str, bytes]) -> bytes:
    """Pack an output with unchanged-when-possible member bytes."""
    if len(parts) > ENTRY_COUNT + 200 or sum(map(len, parts.values())) > 80 * MIB:
        raise ValueError("生成文件过大，请减少模板或签名图大小。")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, content in parts.items():
            _part_name(name)
            if len(content) > ENTRY_BYTES:
                raise ValueError("生成文件中有单项资源超过 24 MiB。")
            archive.writestr(name, content)
    return output.getvalue()


def _png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def read_signature(data: bytes) -> dict:
    """Validate and minimally rewrite an ordinary non-interlaced PNG signature."""
    if not data.startswith(PNG_SIGNATURE) or len(data) > PNG_BYTES:
        raise ValueError("签名仅支持不超过 2 MiB 的 PNG 图像。")
    pos = len(PNG_SIGNATURE)
    header = palette = transparency = None
    segments = []
    chunk_count = 0
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + length
        chunk_count += 1
        if end > len(data) or chunk_count > 2048 or not kind.isalpha():
            break
        block = data[pos + 8:end - 4]
        crc, = struct.unpack_from(">I", data, end - 4)
        if zlib.crc32(kind + block) != crc:
            raise ValueError("签名 PNG 的校验不正确。")
        pos = end
        if header is None:
            if kind != b"IHDR" or length != 13:
                break
            header = block
            width, height, depth, color, method, filtering, interlace = struct.unpack(">IIBBBBB", header)
            depths = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}
            if (
                not 1 <= width <= 3200 or not 1 <= height <= 3200 or width * height > 4_000_000
                or depth not in depths.get(color, ()) or method or filtering or interlace
            ):
                raise ValueError("签名须为非隔行 PNG，最长边 3,200 像素、总像素不超过 400 万。")
        elif kind == b"PLTE" and not segments and palette is None:
            if color in {0, 4} or length % 3 or not 1 <= length // 3 <= (2**depth if color == 3 else 256):
                break
            palette = block
        elif kind == b"tRNS" and not segments and transparency is None:
            valid = (color == 0 and length == 2) or (color == 2 and length == 6)
            valid |= color == 3 and bool(palette) and 1 <= length <= len(palette) // 3
            if not valid:
                break
            transparency = block
        elif kind == b"IDAT":
            segments.append(block)
        elif kind == b"IEND" and length == 0 and pos == len(data) and segments:
            if color == 3 and not palette:
                break
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
            stride = 1 + (width * channels * depth + 7) // 8
            expected = height * stride
            try:
                decoder = zlib.decompressobj()
                compressed = b"".join(segments)
                pixels = decoder.decompress(compressed, expected + 1)
            except zlib.error:
                break
            if not decoder.eof or decoder.unused_data or len(pixels) != expected or any(x > 4 for x in pixels[::stride]):
                break
            out = [PNG_SIGNATURE, _png_chunk(b"IHDR", header)]
            if palette is not None:
                out.append(_png_chunk(b"PLTE", palette))
            if transparency is not None:
                out.append(_png_chunk(b"tRNS", transparency))
            out.extend((_png_chunk(b"IDAT", compressed), _png_chunk(b"IEND", b"")))
            return {"data": b"".join(out), "width": width, "height": height}
        elif kind[:1].isupper() or kind in {b"tRNS", b"acTL", b"fcTL", b"fdAT"}:
            break
    raise ValueError("无法读取签名 PNG，请重新导出为普通静态 PNG。")
