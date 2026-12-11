"""Self-contained dashboard sections with report-local row references and lazy browser loading."""
from collections import Counter
import json
import re

DATA_TAG = '<script type="application/json" id="report-data">'
PART = re.compile(r'<script type="application/json" id="report-part-(\d+-[a-zA-Z]+)">(.*?)</script>', re.S)
DETAIL_FIELDS = (
    "urls", "assets", "scripts", "images", "changes", "reviews", "secrets", "items", "groups",
    "suggestions", "extra", "riskGroups", "reviewGroups", "featureWalk", "featureWalks",
    "featureDiscovery", "hostCoverage", "notObservedUrls", "imageAssets", "verifiedFindings",
)


def script_data(value):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for part in value:
            yield from strings(part)
    elif isinstance(value, dict):
        for key, part in value.items():
            yield str(key)
            yield from strings(part)


def map_strings(value, transform):
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, (list, tuple)):
        return [map_strings(part, transform) for part in value]
    if isinstance(value, dict):
        return {transform(str(key)): map_strings(part, transform) for key, part in value.items()}
    return value


def overview_details(run):
    """Compact counts for the report home, so it never has to open packet traces or images."""
    urls = run["urls"]
    sources = {part.strip() for row in urls if len(row) > 4 and isinstance(row[4], str)
               for part in row[4].split(",") if part.strip() not in ("", "-", "'-")}
    details = {"sourceTypes": len(sources)}
    if isinstance(run.get("scripts"), list):
        details["scripts"] = len({v for v in run["scripts"] if isinstance(v, str) and v not in ("", "-", "'-")})
    if isinstance(run.get("images"), list):
        # Match the gallery's supported basename filter; filenames are not proof of capture success.
        details["imageFiles"] = len({name for name in run["images"] if isinstance(name, str)
                                     and not re.search(r"[/\\:\x00-\x1f]", name)
                                     and re.search(r"\.(png|jpe?g|webp)$", name, re.I)})
    if isinstance(run.get("secrets"), list):
        details["secrets"] = len(run["secrets"])
    if isinstance(run.get("riskGroups"), list) and type(run.get("riskSourceIndex")) is int:
        details["rules"] = sum(not re.match(r"^검사 제외 규칙 일치(?:$|[ ·/])|^\[Warning\]", g["evidence"])
                               for g in run["riskGroups"] if isinstance(g, dict) and isinstance(g.get("evidence"), str))
    discovery = run.get("featureDiscovery")
    if isinstance(discovery, dict) and isinstance(discovery.get("pages"), list):
        pages = discovery["pages"]
        if all(isinstance(p, dict) and isinstance(p.get("features"), list) for p in pages):
            details.update(featurePages=len(pages), features=sum(len(p["features"]) for p in pages))
    walks = run.get("featureWalks")
    if not isinstance(walks, list) and isinstance(run.get("featureWalk"), dict):
        walks = [run["featureWalk"]]
    if walks and all(isinstance(w, dict) and isinstance(w.get("features"), list) for w in walks):
        features = [feature for walk in walks for feature in walk["features"]]
        if all(isinstance(f, dict) and isinstance(f.get("rows"), list) for f in features):
            details["packets"] = sum(isinstance(row, dict) and row.get("state") == "response"
                                     for feature in features for row in feature["rows"])
    return details


def summary(run):
    urls, reviews = run["urls"], run["reviews"]
    return {
        "dashboardDetails": overview_details(run),
        "urlCount": len(urls), "assetCount": len(run["assets"]), "reviewCount": len(reviews),
        "reviewGroupCount": len(run.get("reviewGroups", run["groups"])),
        "changeCount": len(run["changes"]), "recentChanges": run["changes"][:6],
        "freshCount": sum(row[5] == "🆕 NEW" for row in urls),
        "topHosts": Counter(row[1] or "" for row in urls).most_common(4),
        "statuses": dict(Counter(row[2] or "상태 없음" for row in urls)),
        "reviewStates": dict(Counter(row[1] for row in reviews)),
        "suggestionCount": len(run["suggestions"]),
        "hasFeatures": bool(run.get("featureWalks") or run.get("featureWalk") or run.get("featureDiscovery")),
    }


def dashboard_blocks(runs):
    manifest, parts = [], []
    for index, run in enumerate(runs):
        fields = [field for field in DETAIL_FIELDS if field in run]
        # The first entries are the URL table, in row order. Subsequent entries deduplicate
        # recurring long labels, notes and source names across detail sections.
        unique = dict.fromkeys(row[0] for row in run["urls"])
        repeated = Counter(s for field in fields for s in strings(run[field]) if len(s) >= 12)
        unique.update(dict.fromkeys(s for s, count in repeated.items() if count >= 3))
        pool = list(unique)
        refs = {s: "@" + str(i) for i, s in enumerate(pool)}

        def encode(s):
            return refs.get(s, "@" + s if s.startswith("@") else s)

        def section(name, value):
            parts.append(f'<script type="application/json" id="report-part-{index}-{name}">' +
                         script_data(value) + '</script>')

        section("pool", pool)
        for name in fields:
            value = run[name]
            if name == "items" and value and all(isinstance(item, dict) and item.keys() == value[0].keys()
                                                  for item in value):
                columns = list(value[0])
                value = {"columns": columns, "rows": [[item[k] for k in columns] for item in value]}
            section(name, map_strings(value, encode))
        manifest.append({"head": {k: v for k, v in run.items() if k not in fields},
                         "fields": fields, "summary": summary(run)})
    return DATA_TAG + script_data({"schema": 2, "runs": manifest}) + '</script>\n' + '\n'.join(parts)


def unpack_document(document):
    _, found, remainder = document.partition(DATA_TAG)
    if not found:
        raise ValueError("Passive Scan HTML 보고서의 데이터가 없습니다.")
    payload = json.loads(remainder.partition("</script>")[0])
    if not isinstance(payload, dict) or payload.get("schema") not in (1, 2):
        raise ValueError("지원하지 않는 HTML 보고서 형식입니다.")
    if payload["schema"] == 1:
        return payload
    sections = {m[1]: m[2] for m in PART.finditer(document)}
    runs = []
    try:
        for i, descriptor in enumerate(payload["runs"]):
            run = dict(descriptor["head"])
            pool = json.loads(sections[f"{i}-pool"])

            def decode(s):
                if s.startswith("@@"):
                    return s[1:]
                if s.startswith("@"):
                    digits = s[1:]
                    if not digits.isascii() or not digits.isdigit():
                        raise ValueError("잘못된 보고서 데이터 참조입니다.")
                    return pool[int(digits)]
                return s

            for field in descriptor["fields"]:
                value = map_strings(json.loads(sections[f"{i}-{field}"]), decode)
                if field == "items" and isinstance(value, dict):
                    value = [dict(zip(value["columns"], row, strict=True)) for row in value["rows"]]
                run[field] = value
            runs.append(run)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("보고서의 상세 데이터를 읽을 수 없습니다.") from exc
    return {"schema": 1, "runs": runs}
