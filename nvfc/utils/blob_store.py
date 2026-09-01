import os
from typing import Any, Dict, Optional

DEFAULT_PRESIGNED_URL_EXPIRES_IN = 3600


class BlobStoreConfigurationError(RuntimeError):
    pass


class BlobStoreManager:
    def __init__(
        self,
        bucket_name: str,
        endpoint_url: Optional[str] = None,
        region_name: Optional[str] = None,
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        session_token: Optional[str] = None,
        addressing_style: str = "auto",
        expires_in: int = DEFAULT_PRESIGNED_URL_EXPIRES_IN,
        client: Optional[Any] = None,
    ):
        if not bucket_name:
            raise BlobStoreConfigurationError("S3 bucket name is required to create pre-signed URLs.")
        self.bucket_name = bucket_name
        self.endpoint_url = endpoint_url
        self.region_name = region_name
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.session_token = session_token
        self.addressing_style = addressing_style
        self.expires_in = int(expires_in or DEFAULT_PRESIGNED_URL_EXPIRES_IN)
        self._client = client

    @classmethod
    def from_config(cls, config: Dict[str, Any], bucket_name: Optional[str] = None):
        endpoint_url = (
            config.get("S3_ENDPOINT_URL")
            or config.get("AWS_S3_ENDPOINT_URL")
            or os.environ.get("S3_ENDPOINT_URL")
            or os.environ.get("AWS_S3_ENDPOINT_URL")
        )
        return cls(
            bucket_name=bucket_name
            or config.get("S3_BUCKET_NAME")
            or config.get("BLOB_BUCKET_NAME")
            or os.environ.get("S3_BUCKET_NAME")
            or os.environ.get("BLOB_BUCKET_NAME"),
            endpoint_url=endpoint_url,
            region_name=config.get("AWS_REGION")
            or config.get("AWS_DEFAULT_REGION")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1",
            access_key_id=config.get("AWS_ACCESS_KEY_ID") or os.environ.get("AWS_ACCESS_KEY_ID"),
            secret_access_key=config.get("AWS_SECRET_ACCESS_KEY") or os.environ.get("AWS_SECRET_ACCESS_KEY"),
            session_token=config.get("AWS_SESSION_TOKEN") or os.environ.get("AWS_SESSION_TOKEN"),
            addressing_style=config.get("S3_ADDRESSING_STYLE")
            or os.environ.get("S3_ADDRESSING_STYLE")
            or ("path" if endpoint_url else "auto"),
            expires_in=config.get("S3_PRESIGNED_URL_EXPIRES_IN")
            or os.environ.get("S3_PRESIGNED_URL_EXPIRES_IN")
            or DEFAULT_PRESIGNED_URL_EXPIRES_IN,
        )

    @property
    def client(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise BlobStoreConfigurationError("boto3 is required to create pre-signed URLs.") from exc

            client_kwargs = {
                "region_name": self.region_name,
                "config": Config(s3={"addressing_style": self.addressing_style}),
            }
            if self.endpoint_url:
                client_kwargs["endpoint_url"] = self.endpoint_url
            if self.access_key_id and self.secret_access_key:
                client_kwargs["aws_access_key_id"] = self.access_key_id
                client_kwargs["aws_secret_access_key"] = self.secret_access_key
            if self.session_token:
                client_kwargs["aws_session_token"] = self.session_token
            self._client = boto3.client("s3", **client_kwargs)
        return self._client

    def create_presigned_access(
        self,
        operation: str,
        key: str,
        expires_in: Optional[int] = None,
        fields: Optional[Dict[str, Any]] = None,
        conditions: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        operation = self._normalize_operation(operation)
        if not key:
            raise ValueError("S3 object key is required.")

        if operation == "post":
            return self.create_presigned_post(key, expires_in=expires_in, fields=fields, conditions=conditions)
        if operation == "put":
            return self.create_presigned_url("put_object", key, "PUT", expires_in=expires_in, params=params)
        return self.create_presigned_url("get_object", key, "GET", expires_in=expires_in, params=params)

    def create_presigned_post(
        self,
        key: str,
        expires_in: Optional[int] = None,
        fields: Optional[Dict[str, Any]] = None,
        conditions: Optional[Any] = None,
    ) -> Dict[str, Any]:
        kwargs = {
            "Bucket": self.bucket_name,
            "Key": key,
            "ExpiresIn": self._resolve_expires_in(expires_in),
        }
        if fields is not None:
            kwargs["Fields"] = fields
        if conditions is not None:
            kwargs["Conditions"] = conditions
        presigned_post = self.client.generate_presigned_post(**kwargs)
        return {
            "operation": "post",
            "bucket": self.bucket_name,
            "key": key,
            "expires_in": kwargs["ExpiresIn"],
            "url": presigned_post["url"],
            "fields": presigned_post["fields"],
        }

    def create_presigned_url(
        self,
        client_method: str,
        key: str,
        http_method: str,
        expires_in: Optional[int] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        resolved_expires_in = self._resolve_expires_in(expires_in)
        merged_params = {"Bucket": self.bucket_name, "Key": key}
        if params:
            merged_params.update(params)
            merged_params["Bucket"] = self.bucket_name
            merged_params["Key"] = key
        url = self.client.generate_presigned_url(
            ClientMethod=client_method,
            Params=merged_params,
            ExpiresIn=resolved_expires_in,
            HttpMethod=http_method,
        )
        return {
            "operation": "put" if client_method == "put_object" else "get",
            "bucket": self.bucket_name,
            "key": key,
            "expires_in": resolved_expires_in,
            "url": url,
        }

    def _resolve_expires_in(self, expires_in: Optional[int]) -> int:
        return int(expires_in or self.expires_in)

    def _normalize_operation(self, operation: str) -> str:
        operation = (operation or "").lower()
        if operation in ("post", "upload", "presigned_post"):
            return "post"
        if operation in ("put", "put_object"):
            return "put"
        if operation in ("get", "download", "get_object"):
            return "get"
        raise ValueError("S3 operation must be one of: post, put, get.")
