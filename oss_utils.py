import logging
import os
import time

import jwt
import oss2
from oss2.credentials import EnvironmentVariableCredentialsProvider

from .config import get_kling_credentials, get_oss_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


def _build_bucket():
    settings = get_oss_settings()
    if not settings["bucket_name"]:
        raise ValueError("OSS bucket_name is empty. Please set it in config.ini under [oss].")

    auth = None
    if settings["access_key"] or settings["secret_key"]:
        if not settings["access_key"] or not settings["secret_key"]:
            raise ValueError("OSS access_key or secret_key is missing. Fill both or rely on environment variables.")
        auth = oss2.Auth(settings["access_key"], settings["secret_key"])
    else:
        try:
            auth = oss2.ProviderAuthV4(EnvironmentVariableCredentialsProvider())
        except Exception as exc:  # pragma: no cover - best effort logging
            logger.error("Failed to init OSS env credentials provider: %s", exc)
            auth = None

    if auth is None:
        raise ValueError(
            "OSS credentials not configured. Set OSS_ACCESS_KEY_ID/OSS_ACCESS_KEY_SECRET "
            "environment variables or fill the [oss] section in config.ini."
        )

    bucket = oss2.Bucket(auth, settings["endpoint"], settings["bucket_name"], region=settings["region"])
    return bucket, settings


def upload_file_to_oss(file_path):
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"File not found for OSS upload: {file_path}")

    bucket, settings = _build_bucket()
    object_name = os.path.basename(file_path)

    with open(file_path, "rb") as f:
        bucket.put_object(object_name, f)

    domain = settings.get("custom_domain") or ""
    if domain:
        base = domain.rstrip("/")
        image_url = f"{base}/{object_name}"
    else:
        endpoint = settings["endpoint"].replace("https://", "").replace("http://", "").rstrip("/")
        image_url = f"https://{settings['bucket_name']}.{endpoint}/{object_name}"

    logger.info("Uploaded to OSS: %s", image_url)
    return image_url


def generate_kling_token():
    access_key, secret_key = get_kling_credentials()
    headers = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": access_key,
        "exp": int(time.time()) + 1800,
        "nbf": int(time.time()) - 5,
    }
    token = jwt.encode(payload, secret_key, algorithm="HS256", headers=headers)
    return token.decode("utf-8") if isinstance(token, bytes) else token
