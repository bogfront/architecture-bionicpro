import hashlib
import hmac

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import ClientError

from .config import settings

_s3 = boto3.client(
    "s3",
    endpoint_url=settings.s3_endpoint_url,
    aws_access_key_id=settings.s3_access_key,
    aws_secret_access_key=settings.s3_secret_key,
    config=BotoConfig(signature_version="s3v4"),
)

_PUBLIC_READ_POLICY = """{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": "*",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::%s/*"
    }
  ]
}"""


def ensure_bucket() -> None:
    """Create the reports bucket and make objects in it publicly readable.

    Objects are cheap to make public here because their names are
    unguessable per-version HMACs (see object_key_for) — the bucket
    contents aren't an index anyone can browse or enumerate by username.
    """
    try:
        _s3.head_bucket(Bucket=settings.s3_bucket)
    except ClientError:
        _s3.create_bucket(Bucket=settings.s3_bucket)
    _s3.put_bucket_policy(
        Bucket=settings.s3_bucket,
        Policy=_PUBLIC_READ_POLICY % settings.s3_bucket,
    )


def object_key_for(username: str, mart_version: str) -> str:
    """Deterministic-but-unguessable cache key for a (user, mart version)
    pair. Same user + same Airflow run -> same key -> cache hit. A new
    Airflow run changes mart_version, which naturally mints a new key —
    that's the cache invalidation mechanism, no manual purge needed."""
    digest = hmac.new(
        settings.link_secret.encode(), f"{username}:{mart_version}".encode(), hashlib.sha256
    ).hexdigest()
    return f"{digest}.csv"


def exists(object_key: str) -> bool:
    try:
        _s3.head_object(Bucket=settings.s3_bucket, Key=object_key)
        return True
    except ClientError:
        return False


def put_report(object_key: str, content: str) -> None:
    _s3.put_object(
        Bucket=settings.s3_bucket,
        Key=object_key,
        Body=content.encode("utf-8"),
        ContentType="text/csv",
    )


def cdn_url_for(object_key: str) -> str:
    return f"{settings.cdn_base_url}/{settings.s3_bucket}/{object_key}"
