"""Security-only helpers shared by authentication and public API shaping."""
import hashlib
import hmac
import json
import secrets


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return f"{salt}${digest}"


def verify_password(password, stored):
    try:
        salt, expected = stored.split("$", 1)
        actual = password_hash(password, salt).split("$", 1)[1]
        return hmac.compare_digest(actual, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def redact_prompt_fields(value):
    """Deep-copy API data while removing provider prompt internals."""
    def clean(item):
        if isinstance(item, dict):
            return {
                key: clean(child)
                for key, child in item.items()
                if key not in {"prompt", "negative_prompt", "video_prompt", "visual_prompt"}
            }
        if isinstance(item, list):
            return [clean(child) for child in item]
        return item
    return clean(json.loads(json.dumps(value, ensure_ascii=False)))
