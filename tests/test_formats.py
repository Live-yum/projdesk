"""Roundtrip tests with small, synthetic Office packages and PNGs."""

import struct
import unittest
import zlib

from promaga.formats import OFFICE_BYTES, OFFICE_MAIN, PNG_SIGNATURE, read_office, read_signature, write_office


def make_package(kind):
    part, mime = OFFICE_MAIN[kind]
    return {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Override PartName="/{part}" ContentType="{mime}"/></Types>'
        ).encode(),
        "_rels/.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="{part}"/>'
            '</Relationships>'
        ).encode(),
        part: b'<document/>',
    }


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


class OfficeFormatTests(unittest.TestCase):
    def test_word_roundtrip_preserves_original_parts(self):
        parts = make_package("docx")
        parts["word/document.xml"] = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{{甲方}}</w:t></w:r></w:p></w:body></w:document>'.encode()
        parts["word/header1.xml"] = b'<header/>'
        parts["word/printerSettings/printerSettings1.bin"] = b'ordinary print settings fixture'
        self.assertEqual(read_office(write_office(parts), "docx"), parts)

    def test_excel_roundtrip_preserves_formula_and_chart_bytes(self):
        parts = make_package("xlsx")
        parts["xl/workbook.xml"] = b'<workbook/>'
        parts["xl/worksheets/sheet1.xml"] = b'<worksheet><sheetData><row r="1"><c r="A1"><v>3</v></c><c r="A2"><f>SUM(A1)</f><v>3</v></c></row></sheetData></worksheet>'
        parts["xl/charts/chart1.xml"] = b'<chartSpace><chart/></chartSpace>'
        self.assertEqual(read_office(write_office(parts), "xlsx"), parts)

    def test_excel_file_labelled_as_word_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "格式不一致"):
            read_office(write_office(make_package("xlsx")), "docx")

    def test_empty_invalid_or_oversized_package_is_rejected(self):
        for payload in (b"", b"not office", b"a" * (OFFICE_BYTES + 1)):
            with self.subTest(size=len(payload)):
                with self.assertRaises(ValueError):
                    read_office(payload, "docx")

    def test_missing_main_file_is_rejected(self):
        parts = make_package("docx")
        del parts["word/document.xml"]
        with self.assertRaisesRegex(ValueError, "缺少"):
            read_office(write_office(parts), "docx")

    def test_ordinary_external_hyperlink_unsupported_by_policy(self):
        parts = make_package("docx")
        parts["word/_rels/document.xml.rels"] = (
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.org/" TargetMode="External"/>'
            b'</Relationships>'
        )
        with self.assertRaisesRegex(ValueError, "外部链接"):
            read_office(write_office(parts), "docx")


class PngFormatTests(unittest.TestCase):
    def test_rgba_alpha_preserved_and_metadata_removed(self):
        header = struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0)
        pixels = zlib.compress(b"\x00\x12\x34\x56\x00\xab\xcd\xef\xff")
        content = PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"tEXt", b"Comment\x00A test") + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
        result = read_signature(content)
        self.assertEqual((result["width"], result["height"]), (2, 1))
        self.assertNotIn(b"Comment", result["data"])
        self.assertIn(pixels, result["data"])
        self.assertEqual(read_signature(result["data"]), result)
        with self.assertRaises(ValueError):
            read_signature(content[:-2])

    def test_palette_transparency_preserved(self):
        header = struct.pack(">IIBBBBB", 2, 1, 1, 3, 0, 0, 0)
        content = PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"PLTE", b"\x00\x00\x00\xff\xff\xff") + chunk(b"tRNS", b"\x00\xff") + chunk(b"IDAT", zlib.compress(b"\x00\x40")) + chunk(b"IEND", b"")
        self.assertEqual(read_signature(content)["data"], content)


if __name__ == "__main__":
    unittest.main()
