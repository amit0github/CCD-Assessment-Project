"""Private S3 storage for already-encrypted document envelopes."""

import os
import re
from contextlib import closing
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

PREFIX = "documents/"


class S3Storage:
    def __init__(self, client, bucket: str):
        self.client = client
        self.bucket = bucket

    @classmethod
    def configured(cls) -> "S3Storage":
        bucket = os.getenv("CLOUDVAULT_S3_BUCKET", "")
        region = os.getenv("AWS_REGION", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
            raise ValueError("CLOUDVAULT_S3_BUCKET must name a private bucket without dots")
        if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+", region):
            raise ValueError("AWS_REGION must specify the bucket region")
        # Boto3 resolves temporary credentials from the EC2 instance profile.
        client = boto3.client(
            "s3",
            region_name=region,
            use_ssl=True,
            config=Config(
                ignore_configured_endpoint_urls=True,
                connect_timeout=3,
                read_timeout=10,
                retries={"mode": "standard", "total_max_attempts": 3},
            ),
        )
        return cls(client, bucket)

    def put(self, document_id: UUID, ciphertext: bytes) -> None:
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=PREFIX + document_id.hex,
                Body=ciphertext,
                ContentType="application/octet-stream",
                ServerSideEncryption="AES256",
                IfNoneMatch="*",
            )
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 412:
                raise FileExistsError("Document already exists") from None
            raise OSError("S3 write failed") from None
        except BotoCoreError:
            raise OSError("S3 write failed") from None

    def get(self, document_id: UUID, max_bytes: int) -> bytes:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=PREFIX + document_id.hex)
            with closing(response["Body"]) as body:
                return body.read(max_bytes + 1)
        except ClientError as exc:
            # A 403 may mean a missing key or denied access. Never infer absence from it.
            if exc.response["Error"]["Code"] == "NoSuchKey":
                raise FileNotFoundError("Document object missing") from None
            raise OSError("S3 read failed") from None
        except BotoCoreError:
            raise OSError("S3 read failed") from None

    def delete(self, document_id: UUID) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=PREFIX + document_id.hex)
        except (ClientError, BotoCoreError):
            raise OSError("S3 deletion failed") from None
