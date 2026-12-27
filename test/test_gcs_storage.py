import unittest

from app.gcs_storage import (
    MAX_UPLOAD_BYTES,
    create_upload_ticket,
    normalize_upload_content_type,
    parse_service_account_info,
    parse_server_fallback_payload,
    verify_upload_pin,
)


class FakeStorageClient:
    def __init__(self):
        self.arguments = None

    def generate_signed_post_policy_v4(self, bucket_name, object_name, **kwargs):
        self.arguments = (bucket_name, object_name, kwargs)
        return {
            "url": "https://storage.googleapis.com/example",
            "fields": {"key": object_name, "policy": "signed"},
        }


class FakeBucket:
    name = "example-bucket"

    def __init__(self):
        self.client = FakeStorageClient()


class GCSUploadTests(unittest.TestCase):
    def test_infers_pdf_from_mime_type_without_extension(self):
        self.assertEqual(
            normalize_upload_content_type("scan", "application/pdf"),
            "application/pdf",
        )

    def test_uses_extension_when_mobile_browser_omits_mime_type(self):
        self.assertEqual(
            normalize_upload_content_type("page.PNG", ""),
            "image/png",
        )

    def test_normalizes_octet_stream_pdf_from_filename(self):
        self.assertEqual(
            normalize_upload_content_type("scan.pdf", "application/octet-stream"),
            "application/pdf",
        )

    def test_rejects_unsupported_types(self):
        with self.assertRaises(ValueError):
            normalize_upload_content_type("archive.zip", "application/zip")

    def test_upload_pin_is_compared_without_timing_shortcuts(self):
        self.assertTrue(verify_upload_pin("a" * 32, "a" * 32))
        self.assertFalse(verify_upload_pin("wrong", "a" * 32))

    def test_accepts_toml_service_account_table(self):
        info = {"type": "service_account", "project_id": "test-project"}
        self.assertEqual(parse_service_account_info(info), info)

    def test_accepts_json_service_account_string(self):
        self.assertEqual(
            parse_service_account_info(
                '{"type":"service_account","project_id":"test-project"}'
            ),
            {"type": "service_account", "project_id": "test-project"},
        )

    def test_parses_server_fallback_bytes_and_diagnostics(self):
        metadata = {
            "request_id": "request-1",
            "upload_id": "upload-1",
            "error_name": "TypeError",
            "status": 0,
            "online": True,
        }
        payload = (
            b'{"request_id":"request-1","upload_id":"upload-1",'
            b'"error_name":"TypeError","status":0,"online":true}\n%PDF-1.7'
        )

        request_id, upload_id, diagnostic, file_bytes = parse_server_fallback_payload(
            payload
        )

        self.assertEqual((request_id, upload_id), ("request-1", "upload-1"))
        self.assertEqual(diagnostic, metadata)
        self.assertEqual(file_bytes, b"%PDF-1.7")

    def test_rejects_fallback_payload_without_matching_upload_ids(self):
        with self.assertRaisesRegex(ValueError, "verify"):
            parse_server_fallback_payload(
                b'{"request_id":[]}' + b"\n" + b"%PDF-1.7"
            )

    def test_signed_post_policy_limits_size_and_sanitizes_filename(self):
        bucket = FakeBucket()
        ticket = create_upload_ticket(
            bucket=bucket,
            request_id="request-1",
            name="../../book page.pdf",
            declared_type="application/pdf",
            size=4096,
        )

        self.assertEqual(ticket["url"], "https://storage.googleapis.com/example")
        self.assertTrue(ticket["object_name"].startswith("temporary/"))
        self.assertTrue(ticket["object_name"].endswith("book_page.pdf"))
        self.assertEqual(ticket["content_type"], "application/pdf")
        _, object_name, policy_args = bucket.client.arguments
        self.assertEqual(object_name, ticket["object_name"])
        self.assertIn(
            ["content-length-range", 1, MAX_UPLOAD_BYTES],
            policy_args["conditions"],
        )

    def test_rejects_files_over_upload_limit(self):
        with self.assertRaisesRegex(ValueError, "20 MB"):
            create_upload_ticket(
                FakeBucket(),
                "request-1",
                "large.pdf",
                "application/pdf",
                MAX_UPLOAD_BYTES + 1,
            )


if __name__ == "__main__":
    unittest.main()
