"""Numeric input and fixed result labels for a report quality review."""


METRIC_FIELDS = (
    "totalUrls", "observedUrls", "missingStatus", "duplicateUrls", "clientErrors", "serverErrors",
)


def validate_metrics(metrics):
    if not isinstance(metrics, dict) or set(metrics) != set(METRIC_FIELDS):
        raise ValueError("invalid report quality metrics")
    if any(type(value) is not int or not 0 <= value < 2**53 for value in metrics.values()):
        raise ValueError("invalid report quality counts")
    total = metrics["totalUrls"]
    observed = metrics["observedUrls"]
    if (observed + metrics["missingStatus"] != total
            or metrics["duplicateUrls"] > max(0, total - 1)
            or metrics["clientErrors"] + metrics["serverErrors"] > observed):
        raise ValueError("inconsistent report quality counts")
    return {field: metrics[field] for field in METRIC_FIELDS}


def allowed_checks(metrics):
    applicable = (
        (metrics["totalUrls"] == 0, "coverage"),
        (metrics["clientErrors"] + metrics["serverErrors"] > 0, "http_errors"),
        (metrics["duplicateUrls"] > 0, "duplicates"),
        (metrics["missingStatus"] > 0, "missing_status"),
    )
    return tuple(code for condition, code in applicable if condition) or ("consistent",)


def validate_checks(checks, metrics):
    allowed = allowed_checks(metrics)
    if (not isinstance(checks, list) or not 1 <= len(checks) <= len(allowed)
            or any(code not in allowed for code in checks) or len(set(checks)) != len(checks)):
        raise ValueError("invalid report quality checks")
    return checks


def report_metrics(run):
    urls = set()
    total = observed = client_errors = server_errors = 0
    for row in run["urls"]:
        if not isinstance(row, (list, tuple)) or not row or not isinstance(row[0], str) or not row[0]:
            continue
        total += 1
        urls.add(row[0])
        value = str(row[2]) if len(row) > 2 else ""
        if len(value) != 3 or not value.isascii() or not value.isdecimal():
            continue
        status = int(value)
        if 100 <= status < 600:
            observed += 1
            client_errors += 400 <= status < 500
            server_errors += 500 <= status < 600
    return validate_metrics({
        "totalUrls": total, "observedUrls": observed, "missingStatus": total - observed,
        "duplicateUrls": total - len(urls), "clientErrors": client_errors, "serverErrors": server_errors,
    })
