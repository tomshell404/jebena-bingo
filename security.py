import hashlib
import hmac
import json
import secrets
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import settings


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, hex_hash = stored_hash.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), hex_hash)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SESSION_SECRET, salt="jebena-web-auth")


def create_web_token(user_id: int) -> str:
    return _serializer().dumps({"uid": user_id})


def verify_web_token(token: str, max_age_seconds: int = 60 * 60 * 24 * 30) -> Optional[int]:
    if not token:
        return None
    try:
        data = _serializer().loads(token, max_age=max_age_seconds)
        uid = data.get("uid")
        return int(uid) if uid is not None else None
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return None


def validate_telegram_init_data(init_data: str, bot_token: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Validates Telegram WebApp.initData using HMAC-SHA256 per Telegram Bot API spec.
    Returns parsed user/init dict if valid, or None if invalid.
    """
    token = bot_token or settings.BOT_TOKEN
    if not init_data or not token:
        return None

    parsed_pairs = parse_qsl(init_data, keep_blank_values=True)
    data_map: Dict[str, str] = {}
    received_hash: Optional[str] = None

    for key, value in parsed_pairs:
        if key == "hash":
            received_hash = value
        else:
            data_map[key] = value

    if not received_hash:
        return None

    data_check_string = "\n".join(f"{k}={data_map[k]}" for k in sorted(data_map.keys()))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        return None

    user_json = data_map.get("user")
    if not user_json:
        return None

    try:
        user_data = json.loads(user_json)
    except json.JSONDecodeError:
        return None

    return {
        "user": user_data,
        "auth_date": data_map.get("auth_date"),
        "query_id": data_map.get("query_id"),
    }
