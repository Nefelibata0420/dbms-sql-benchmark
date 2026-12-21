import hashlib
import json

def stable_id(prefix: str, value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
    return f"{prefix}-{hashlib.sha1(raw).hexdigest()[:12]}"
