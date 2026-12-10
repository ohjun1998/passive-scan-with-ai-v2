"""Check the scope of URLs in saved search-index records."""
from urllib.parse import urlsplit


def scoped_url(url, target):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in ("http", "https") or parsed.username is not None:
            return False
    except ValueError:
        return False
    return host.endswith(target[1:]) if target.startswith("*.") else host == target
