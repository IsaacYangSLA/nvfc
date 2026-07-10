import unittest
from unittest.mock import patch

from flask import Flask

from nvfc.tracker import apis


class FakeBlobStore:
    def __init__(self):
        self.calls = []

    def create_presigned_access(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return {
            "operation": "post",
            "bucket": "bucket-a",
            "key": "prefix/blob-1",
            "expires_in": 60,
            "url": "https://s3.example/post",
            "fields": {"key": "prefix/blob-1"},
        }


class TestTrackerAPIHelpers(unittest.TestCase):
    def make_app(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            S3_BUCKET_NAME="config-bucket",
            BLOB_BUCKET_NAME="blob-bucket",
            S3_KEY_PREFIX="prefix",
        )
        app.register_blueprint(apis.s3)
        return app

    def test_get_mandatory_headers_returns_project_study_participant(self):
        headers = {"X-Project": "project-a", "X-Study": "study-a", "X-Pct": "site-a"}

        self.assertEqual(apis.get_mandatory_headers(headers), ("project-a", "study-a", "site-a"))

    def test_get_mandatory_headers_rejects_missing_values(self):
        self.assertIsNone(apis.get_mandatory_headers({"X-Project": "project-a", "X-Study": "study-a"}))

    def test_get_experiment_name_prefers_header_then_query_then_payload(self):
        app = self.make_app()

        with app.test_request_context("/?experiment=query-exp", headers={"X-Experiment": "header-exp"}):
            self.assertEqual(apis.get_experiment_name({"experiment": "payload-exp"}), "header-exp")
        with app.test_request_context("/?experiment=query-exp"):
            self.assertEqual(apis.get_experiment_name({"experiment": "payload-exp"}), "query-exp")
        with app.test_request_context("/"):
            self.assertEqual(apis.get_experiment_name({"exp_name": "payload-exp"}), "payload-exp")

    def test_get_blob_key_accepts_explicit_key(self):
        app = self.make_app()

        with app.app_context():
            self.assertEqual(apis.get_blob_key({"Key": "custom/blob-1", "blob_id": "ignored"}), "custom/blob-1")

    def test_get_blob_key_uses_prefix_for_blob_id(self):
        app = self.make_app()

        with app.app_context():
            self.assertEqual(apis.get_blob_key({"blob_id": "blob-1"}), "prefix/blob-1")

    def test_get_blob_key_requires_key_or_blob_id(self):
        app = self.make_app()

        with app.app_context(), self.assertRaisesRegex(ValueError, "Either key or blob_id is required"):
            apis.get_blob_key({})

    def test_get_bucket_name_prefers_config_before_payload(self):
        app = self.make_app()

        with app.app_context():
            self.assertEqual(apis.get_bucket_name({"bucket_name": "request-bucket"}), "config-bucket")

    def test_get_bucket_name_falls_back_to_payload(self):
        app = self.make_app()
        app.config["S3_BUCKET_NAME"] = ""
        app.config["BLOB_BUCKET_NAME"] = ""

        with app.app_context():
            self.assertEqual(apis.get_bucket_name({"Bucket": "request-bucket"}), "request-bucket")

    def test_get_event_key_decodes_direct_and_s3_event_keys(self):
        self.assertEqual(apis.get_event_key({"Key": "prefix/blob%201"}), "prefix/blob 1")
        self.assertEqual(
            apis.get_event_key({"Records": [{"s3": {"object": {"key": "prefix/blob%202"}}}]}),
            "prefix/blob 2",
        )
        self.assertIsNone(apis.get_event_key({"Records": []}))

    def test_blob_id_from_key_returns_last_path_component(self):
        self.assertEqual(apis.blob_id_from_key("prefix/subdir/blob-1/"), "blob-1")

    def test_s3_done_updates_submission_state_by_blob_id(self):
        app = self.make_app()

        with patch.object(apis.SubmissionManager, "update_state", return_value=object()) as update_state:
            response = app.test_client().post("/api/v1/s3", json={"blob_id": "blob-1"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "success"})
        update_state.assert_called_once_with("blob-1", "uploaded")

    def test_s3_done_extracts_blob_id_from_event_key(self):
        app = self.make_app()

        with patch.object(apis.SubmissionManager, "update_state", return_value=object()) as update_state:
            response = app.test_client().post(
                "/api/v1/s3",
                json={"Records": [{"s3": {"object": {"key": "prefix/blob%201"}}}]},
            )

        self.assertEqual(response.status_code, 200)
        update_state.assert_called_once_with("blob 1", "uploaded")

    def test_s3_done_rejects_missing_or_unknown_blob(self):
        app = self.make_app()

        missing = app.test_client().post("/api/v1/s3", json={})
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.get_json()["status"], "error")

        with patch.object(apis.SubmissionManager, "update_state", return_value=None):
            unknown = app.test_client().post("/api/v1/s3", json={"blob_id": "missing"})
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.get_json()["status"], "error")

    def test_s3_presigned_url_returns_post_compatibility_payload(self):
        app = self.make_app()
        fake_blob_store = FakeBlobStore()

        with patch.object(apis.BlobStoreManager, "from_config", return_value=fake_blob_store) as from_config:
            response = app.test_client().post(
                "/api/v1/s3/presigned-url",
                json={
                    "operation": "post",
                    "blob_id": "blob-1",
                    "expires_in": 60,
                    "fields": {"Content-Type": "application/octet-stream"},
                    "conditions": [["content-length-range", 1, 100]],
                    "params": {"ResponseContentType": "application/octet-stream"},
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "success")
        self.assertEqual(
            payload["presigned_post"], {"url": "https://s3.example/post", "fields": {"key": "prefix/blob-1"}}
        )
        from_config.assert_called_once()
        self.assertEqual(from_config.call_args.kwargs["bucket_name"], "config-bucket")
        args, kwargs = fake_blob_store.calls[0]
        self.assertEqual(args, ("post", "prefix/blob-1"))
        self.assertEqual(kwargs["expires_in"], 60)
        self.assertEqual(kwargs["fields"], {"Content-Type": "application/octet-stream"})
        self.assertEqual(kwargs["conditions"], [["content-length-range", 1, 100]])
        self.assertEqual(kwargs["params"], {"ResponseContentType": "application/octet-stream"})

    def test_s3_presigned_url_converts_configuration_errors_to_bad_request(self):
        app = self.make_app()

        with patch.object(
            apis.BlobStoreManager, "from_config", side_effect=apis.BlobStoreConfigurationError("no bucket")
        ):
            response = app.test_client().post(
                "/api/v1/s3/presigned-url", json={"operation": "get", "blob_id": "blob-1"}
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"status": "error", "message": "no bucket"})

    def test_s3_presigned_url_converts_unexpected_errors_to_server_error(self):
        app = self.make_app()
        fake_blob_store = FakeBlobStore()
        fake_blob_store.create_presigned_access = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom"))

        with patch.object(apis.BlobStoreManager, "from_config", return_value=fake_blob_store):
            response = app.test_client().post(
                "/api/v1/s3/presigned-url", json={"operation": "get", "blob_id": "blob-1"}
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"status": "error", "message": "boom"})


if __name__ == "__main__":
    unittest.main()
