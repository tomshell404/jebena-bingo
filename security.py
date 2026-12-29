import hashlib
import hmac
import json
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl

from config import settings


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
