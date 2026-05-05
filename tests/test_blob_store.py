import unittest

from nvfc.utils.blob_store import BlobStoreConfigurationError, BlobStoreManager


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

    def test_requires_bucket_name(self):
        with self.assertRaises(BlobStoreConfigurationError):
            BlobStoreManager("")

    def test_rejects_unknown_operation(self):
        manager = BlobStoreManager("test-bucket", client=FakeS3Client())

        with self.assertRaises(ValueError):
            manager.create_presigned_access("delete", "blob-id")


if __name__ == "__main__":
    unittest.main()
