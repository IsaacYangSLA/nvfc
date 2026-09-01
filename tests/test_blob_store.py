import unittest
from unittest.mock import Mock, patch

from nvfc.utils.blob_store import DEFAULT_PRESIGNED_URL_EXPIRES_IN, BlobStoreConfigurationError, BlobStoreManager


class FakeS3Client:
    def __init__(self):
        self.presigned_posts = []
        self.presigned_urls = []

    def generate_presigned_post(self, **kwargs):
        self.presigned_posts.append(kwargs)
        return {
            "url": "https://s3.example.test/post",
            "fields": {"key": kwargs["Key"], "policy": "policy"},
        }

    def generate_presigned_url(self, **kwargs):
        self.presigned_urls.append(kwargs)
        return "https://s3.example.test/url"


class TestBlobStoreManager(unittest.TestCase):
    def test_creates_presigned_post(self):
        client = FakeS3Client()
        manager = BlobStoreManager("test-bucket", expires_in=900, client=client)

        result = manager.create_presigned_access("post", "blob-id")

        self.assertEqual(result["operation"], "post")
        self.assertEqual(result["bucket"], "test-bucket")
        self.assertEqual(result["key"], "blob-id")
        self.assertEqual(result["url"], "https://s3.example.test/post")
        self.assertEqual(result["fields"]["key"], "blob-id")
        self.assertEqual(
            client.presigned_posts[0],
            {
                "Bucket": "test-bucket",
                "Key": "blob-id",
                "ExpiresIn": 900,
            },
        )

    def test_creates_presigned_post_with_fields_conditions_and_request_expires(self):
        client = FakeS3Client()
        manager = BlobStoreManager("test-bucket", expires_in=900, client=client)

        result = manager.create_presigned_access(
            "upload",
            "blob-id",
            expires_in=60,
            fields={"Content-Type": "application/octet-stream"},
            conditions=[["content-length-range", 1, 100]],
        )

        self.assertEqual(result["operation"], "post")
        self.assertEqual(result["expires_in"], 60)
        self.assertEqual(
            client.presigned_posts[0],
            {
                "Bucket": "test-bucket",
                "Key": "blob-id",
                "ExpiresIn": 60,
                "Fields": {"Content-Type": "application/octet-stream"},
                "Conditions": [["content-length-range", 1, 100]],
            },
        )

    def test_creates_presigned_get(self):
        client = FakeS3Client()
        manager = BlobStoreManager("test-bucket", expires_in=120, client=client)

        result = manager.create_presigned_access("get", "blob-id")

        self.assertEqual(result["operation"], "get")
        self.assertEqual(result["url"], "https://s3.example.test/url")
        self.assertEqual(
            client.presigned_urls[0],
            {
                "ClientMethod": "get_object",
                "Params": {"Bucket": "test-bucket", "Key": "blob-id"},
                "ExpiresIn": 120,
                "HttpMethod": "GET",
            },
        )

    def test_creates_presigned_get_with_alias_and_params_without_overriding_bucket_or_key(self):
        client = FakeS3Client()
        manager = BlobStoreManager("test-bucket", expires_in=120, client=client)

        result = manager.create_presigned_access(
            "download",
            "blob-id",
            params={
                "Bucket": "wrong-bucket",
                "Key": "wrong-key",
                "ResponseContentType": "application/octet-stream",
            },
        )

        self.assertEqual(result["operation"], "get")
        self.assertEqual(
            client.presigned_urls[0]["Params"],
            {
                "Bucket": "test-bucket",
                "Key": "blob-id",
                "ResponseContentType": "application/octet-stream",
            },
        )

    def test_creates_presigned_put(self):
        client = FakeS3Client()
        manager = BlobStoreManager("test-bucket", expires_in=120, client=client)

        result = manager.create_presigned_access("put_object", "blob-id")

        self.assertEqual(result["operation"], "put")
        self.assertEqual(
            client.presigned_urls[0],
            {
                "ClientMethod": "put_object",
                "Params": {"Bucket": "test-bucket", "Key": "blob-id"},
                "ExpiresIn": 120,
                "HttpMethod": "PUT",
            },
        )

    def test_from_config_prefers_request_bucket_then_config_then_environment(self):
        with patch.dict(
            "os.environ",
            {
                "BLOB_BUCKET_NAME": "env-bucket",
                "AWS_S3_ENDPOINT_URL": "https://env-s3.example",
                "AWS_DEFAULT_REGION": "us-west-2",
                "AWS_ACCESS_KEY_ID": "env-access",
                "AWS_SECRET_ACCESS_KEY": "env-secret",
                "AWS_SESSION_TOKEN": "env-token",
                "S3_PRESIGNED_URL_EXPIRES_IN": "123",
            },
            clear=True,
        ):
            manager = BlobStoreManager.from_config(
                {
                    "S3_BUCKET_NAME": "config-bucket",
                    "S3_ENDPOINT_URL": "https://config-s3.example",
                    "AWS_REGION": "us-east-2",
                    "AWS_ACCESS_KEY_ID": "config-access",
                    "AWS_SECRET_ACCESS_KEY": "config-secret",
                    "AWS_SESSION_TOKEN": "config-token",
                    "S3_PRESIGNED_URL_EXPIRES_IN": "456",
                },
                bucket_name="request-bucket",
            )

        self.assertEqual(manager.bucket_name, "request-bucket")
        self.assertEqual(manager.endpoint_url, "https://config-s3.example")
        self.assertEqual(manager.region_name, "us-east-2")
        self.assertEqual(manager.access_key_id, "config-access")
        self.assertEqual(manager.secret_access_key, "config-secret")
        self.assertEqual(manager.session_token, "config-token")
        self.assertEqual(manager.expires_in, 456)

    def test_from_config_uses_environment_fallbacks_and_default_expiration(self):
        with patch.dict(
            "os.environ",
            {
                "S3_BUCKET_NAME": "env-bucket",
                "S3_ENDPOINT_URL": "https://env-s3.example",
                "AWS_REGION": "us-west-2",
            },
            clear=True,
        ):
            manager = BlobStoreManager.from_config({})

        self.assertEqual(manager.bucket_name, "env-bucket")
        self.assertEqual(manager.endpoint_url, "https://env-s3.example")
        self.assertEqual(manager.region_name, "us-west-2")
        self.assertEqual(manager.addressing_style, "path")
        self.assertEqual(manager.expires_in, DEFAULT_PRESIGNED_URL_EXPIRES_IN)

    def test_ceph_endpoint_defaults_to_path_style(self):
        with patch.dict(
            "os.environ",
            {
                "S3_BUCKET_NAME": "ceph-bucket",
                "S3_ENDPOINT_URL": "https://rgw.example.test",
            },
            clear=True,
        ):
            manager = BlobStoreManager.from_config({})

        self.assertEqual(manager.addressing_style, "path")

    def test_explicit_addressing_style_is_preserved(self):
        with patch.dict(
            "os.environ",
            {
                "S3_BUCKET_NAME": "ceph-bucket",
                "S3_ENDPOINT_URL": "https://rgw.example.test",
                "S3_ADDRESSING_STYLE": "virtual",
            },
            clear=True,
        ):
            manager = BlobStoreManager.from_config({})

        self.assertEqual(manager.addressing_style, "virtual")

    def test_ceph_presigned_url_uses_path_style(self):
        manager = BlobStoreManager(
            "ceph-bucket",
            endpoint_url="https://rgw.example.test",
            region_name="us-east-1",
            access_key_id="access",
            secret_access_key="secret",
            addressing_style="path",
        )

        result = manager.create_presigned_access("get", "blob-id")

        self.assertTrue(result["url"].startswith("https://rgw.example.test/ceph-bucket/blob-id?"))

    def test_client_is_created_lazily_with_boto3_options(self):
        boto3 = Mock()
        manager = BlobStoreManager(
            "test-bucket",
            endpoint_url="http://localhost:9000",
            region_name="us-west-2",
            access_key_id="access",
            secret_access_key="secret",
            session_token="token",
        )

        with patch.dict("sys.modules", {"boto3": boto3}):
            client = manager.client

        self.assertIs(client, boto3.client.return_value)
        boto3.client.assert_called_once()
        call_args, call_kwargs = boto3.client.call_args
        self.assertEqual(call_args, ("s3",))
        self.assertEqual(call_kwargs["region_name"], "us-west-2")
        self.assertEqual(call_kwargs["endpoint_url"], "http://localhost:9000")
        self.assertEqual(call_kwargs["aws_access_key_id"], "access")
        self.assertEqual(call_kwargs["aws_secret_access_key"], "secret")
        self.assertEqual(call_kwargs["aws_session_token"], "token")
        self.assertEqual(call_kwargs["config"].s3["addressing_style"], "auto")

    def test_requires_bucket_name(self):
        with self.assertRaises(BlobStoreConfigurationError):
            BlobStoreManager("")

    def test_requires_object_key(self):
        manager = BlobStoreManager("test-bucket", client=FakeS3Client())

        with self.assertRaisesRegex(ValueError, "S3 object key is required"):
            manager.create_presigned_access("get", "")

    def test_rejects_unknown_operation(self):
        manager = BlobStoreManager("test-bucket", client=FakeS3Client())

        with self.assertRaises(ValueError):
            manager.create_presigned_access("delete", "blob-id")


if __name__ == "__main__":
    unittest.main()
