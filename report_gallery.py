"""Build an offline screenshot gallery from recorded files, without fetching any URLs."""
import argparse
import base64
from collections import Counter, defaultdict
import hashlib
from html import escape
import json
from pathlib import Path
import re
import shutil
from urllib.parse import quote, urlsplit

from report_screenshots import IMAGE_TYPES, MAX_EMBEDDED_BYTES, image_name, merge_manifests, screenshot_url


TEMPLATE = Path(__file__).with_suffix(".html")


def legacy_urls(results):
    mapping = {}

    def add(url):
        valid = screenshot_url(url)
        if valid:
            key = valid.rstrip("/").replace("://", "---").translate(str.maketrans(":/?=&", "-----"))
            mapping[key] = valid

    for path in sorted(results.glob("httpx_results_*.json")):
        if path.is_symlink():
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("status_code") == 200:
                    add(row.get("url"))
    for path in sorted(results.glob("gowitness_console_*.log")):
        if path.is_symlink():
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                for url in re.findall(r'url="?(https?://[^"\s]+)', line):
                    add(url)
    return mapping


def legacy_destination(stem, mapping):
    if stem in mapping:
        return mapping[stem]
    scheme, separator, encoded = stem.partition("---")
    if not separator or scheme not in ("http", "https"):
        return ""
    parts = re.fullmatch(r'([a-zA-Z0-9.-]+?)(?:-(\d{2,5}))?-(.*)', encoded)
    if parts and "." in parts[1]:
        port = ":" + parts[2] if parts[2] else ""
        return screenshot_url(f"{scheme}://{parts[1]}{port}/{parts[3].replace('-', '/')}")
    return screenshot_url(f"{scheme}://{encoded.replace('-', '/')}")


def copy_images(source_dir, output_dir):
    if output_dir.is_symlink() or output_dir.parent.is_symlink():
        raise ValueError("Gallery output must be a directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    images = []
    hashes = set()
    duplicates = 0
    if source_dir.is_dir() and not source_dir.is_symlink():
        for source in sorted(source_dir.iterdir()):
            if not image_name(source.name) or source.is_symlink() or not source.is_file():
                continue
            digest = hashlib.sha256()
            with source.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
            fingerprint = digest.digest()
            if fingerprint in hashes:
                duplicates += 1
                continue
            hashes.add(fingerprint)
            dest = output_dir / source.name
            if dest.is_symlink():
                raise ValueError("Gallery image destination must be a regular file")
            shutil.copyfile(source, dest)
            images.append(dest)
    keep = {path.name for path in images}
    stale = [path for path in output_dir.iterdir() if image_name(path.name) and path.name not in keep
             and (path.is_file() or path.is_symlink())]
    if stale and not (output_dir.parent / "index.html").is_file():
        raise ValueError("Use an empty directory for a new gallery")
    for path in stale:
        path.unlink()
    return images, duplicates


def build_gallery(results, directory):
    images, duplicates = copy_images(results / "screenshots", directory / "images")
    manifest = merge_manifests(results, directory / "manifest.json")
    fallback = legacy_urls(results) if any(path.name not in manifest for path in images) else {}
    portable = sum(path.stat().st_size for path in images) <= MAX_EMBEDDED_BYTES
    groups = defaultdict(list)
    for path in images:
        target = manifest.get(path.name) if path.name in manifest else legacy_destination(path.stem, fallback)
        domain = urlsplit(target).hostname if target else None
        groups[domain or "기타 (Unknown)"].append((path, target))

    navigation = []
    sections = []
    index = 0
    anchor_counts = Counter(host.replace(".", "-") for host in groups)
    for domain, members in sorted(groups.items()):
        legacy_id = domain.replace(".", "-")
        anchor = domain if anchor_counts[legacy_id] > 1 else legacy_id
        domain_id = escape(anchor)
        heading = escape(domain)
        count = len(members)
        navigation.append(f'<a href="#{quote(anchor, safe="")}" class="dash-card" title="{heading} 섹션으로 이동">'
                          f'<h3>🌐 {heading}</h3><span>{count}장</span></a>')
        sections.append(f'<div id="{domain_id}" class="domain-section"><h2 class="domain-title">'
                        f'<span>🌐 {heading}</span><span class="domain-count">총 {count}개</span></h2><div class="gallery">')
        for path, target in members:
            relative = "images/" + quote(path.name, safe="")
            src = relative
            if portable:
                data = base64.b64encode(path.read_bytes()).decode("ascii")
                src = f"data:image/{IMAGE_TYPES[path.suffix.lower()]};base64,{data}"
            label = escape(path.stem)
            link = escape(target or relative)
            link_title = "실제 웹사이트 열기" if target else "원본 이미지 열기"
            sections.append(f'<div class="card"><img src="{src}" alt="{label}" loading="lazy" '
                            f'onclick="openModal({index})" title="클릭하여 확대보기"><div class="info">'
                            f'<a href="{link}" class="main-link" target="_blank" rel="noopener noreferrer" '
                            f'title="{link_title}">{label}</a></div></div>')
            index += 1
        sections.append("</div></div>")
    content = '<div class="dashboard">' + "".join(navigation) + "</div>" + "".join(sections)
    note = f'<p style="color:#ffdd59;font-weight:bold">중복 이미지 {duplicates}장 제거됨</p>' if duplicates else ""
    document = TEMPLATE.read_text(encoding="utf-8").replace("<!--DEDUP-->", note, 1).replace("<!--GALLERY-->", content, 1)
    (directory / "index.html").write_text(document, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    build_gallery(args.results, args.directory)
