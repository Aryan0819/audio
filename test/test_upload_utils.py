import unittest

from app.upload_utils import get_upload_mime_type, has_pdf_header


class UploadUtilsTests(unittest.TestCase):
    def test_recognizes_pdf_from_declared_type_without_extension(self):
        self.assertEqual(
            get_upload_mime_type("scan", "application/pdf", b"%PDF-1.7"),
            "application/pdf",
        )

    def test_recognizes_pdf_from_content_without_metadata(self):
        self.assertEqual(
            get_upload_mime_type("scan", "", b"%PDF-1.7"),
            "application/pdf",
        )

    def test_accepts_pdf_header_within_first_1024_bytes(self):
        data = b" " * 20 + b"%PDF-1.7"
        self.assertTrue(has_pdf_header(data))
        self.assertEqual(
            get_upload_mime_type("scan.pdf", "", data),
            "application/pdf",
        )

    def test_rejects_pdf_header_after_first_1024_bytes(self):
        self.assertFalse(has_pdf_header(b" " * 1024 + b"%PDF-1.7"))


if __name__ == "__main__":
    unittest.main()
