import configparser
import os
from pathlib import Path


CONFIG_PATH = Path(__file__).with_name("config.ini")

DEFAULT_CONFIG = {
    "kling_api": {
        "base_url": "https://api-beijing.klingai.com",
        "model_name": "kling-video-o1",
        "poll_interval": "5",
        "poll_timeout": "600",
    },
    "kling_auth": {
        "access_key": "",
        "secret_key": "",
    },
    "oss": {
        "endpoint": "https://oss-ap-southeast-1.aliyuncs.com",
        "region": "ap-southeast-1",
        "bucket_name": "app-ai-res",
        "custom_domain": "https://ai.static.ad2.cc",
        "access_key": "",
        "secret_key": "",
    },
}


def _load_config():
    cfg = configparser.ConfigParser()
    cfg.read_dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        cfg.read(CONFIG_PATH, encoding="utf-8")
    else:
        print(f"[KlingAI] config.ini not found at {CONFIG_PATH}, using defaults/placeholders.")
    return cfg


CONFIG = _load_config()


def reload_config():
    """Reload config.ini at runtime if the user edits it."""
    global CONFIG
    CONFIG = _load_config()
    return CONFIG


def _safe_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_kling_settings():
    cfg = CONFIG if CONFIG else _load_config()
    base_url = cfg["kling_api"].get("base_url", DEFAULT_CONFIG["kling_api"]["base_url"]).rstrip("/")
    return {
        "base_url": base_url,
        "model_name": cfg["kling_api"].get("model_name", DEFAULT_CONFIG["kling_api"]["model_name"]),
        "poll_interval": _safe_int(cfg["kling_api"].get("poll_interval"), 5),
        "poll_timeout": _safe_int(cfg["kling_api"].get("poll_timeout"), 600),
    }


def get_kling_credentials():
    cfg = CONFIG if CONFIG else _load_config()
    access_key = os.getenv("KLINGAI_API_ACCESS_KEY") or cfg["kling_auth"].get("access_key", "").strip()
    secret_key = os.getenv("KLINGAI_API_SECRET_KEY") or cfg["kling_auth"].get("secret_key", "").strip()

    if not access_key or not secret_key:
        raise ValueError(
            "Kling API credentials are missing. Set env KLINGAI_API_ACCESS_KEY/KLINGAI_API_SECRET_KEY "
            "or fill in the [kling_auth] section of config.ini."
        )

    return access_key, secret_key


def get_oss_settings():
    cfg = CONFIG if CONFIG else _load_config()
    section = cfg["oss"]
    access_key = (
        os.getenv("OSS_ACCESS_KEY_ID")
        or os.getenv("ALIBABA_CLOUD_ACCESS_KEY_ID")
        or section.get("access_key", "").strip()
    )
    secret_key = (
        os.getenv("OSS_ACCESS_KEY_SECRET")
        or os.getenv("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
        or section.get("secret_key", "").strip()
    )

    return {
        "endpoint": section.get("endpoint", DEFAULT_CONFIG["oss"]["endpoint"]),
        "region": section.get("region", DEFAULT_CONFIG["oss"]["region"]),
        "bucket_name": section.get("bucket_name", DEFAULT_CONFIG["oss"]["bucket_name"]),
        "custom_domain": section.get("custom_domain", DEFAULT_CONFIG["oss"]["custom_domain"]),
        "access_key": access_key,
        "secret_key": secret_key,
    }


__all__ = [
    "CONFIG",
    "CONFIG_PATH",
    "get_kling_credentials",
    "get_kling_settings",
    "get_oss_settings",
    "reload_config",
]
