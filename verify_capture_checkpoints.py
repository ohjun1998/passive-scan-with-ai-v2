"""Compare saved screenshot counters with a report using only the original run's artifacts."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from refresh_report import select_html
from report_dashboard import read_dashboard
from report_screenshots import CAPTURE_GROUPS, capture_group, recorded_capture_progress

MAX_CHECKPOINT_BYTES = 512 * 1024 * 1024
MAX_UNPACKED_BYTES = 1024 * 1024 * 1024
MAX_COUNTER_BYTES = 4096
MAX_CHECKPOINT_MEMBERS = 20_000


def unique_keys(pairs):
    mapping = {}
    for key, value in pairs:
        if key in mapping:
            raise ValueError("Duplicate checkpoint key")
        mapping[key] = value
    return mapping


def read_group(archive, group, password, temporary):
    """Authenticate the whole archive; open only the group's fixed-name JSON member."""
    if archive.is_symlink() or not archive.is_file() or not 0 < archive.stat().st_size <= MAX_CHECKPOINT_BYTES:
        raise ValueError("Invalid checkpoint")
    with TemporaryDirectory(dir=temporary) as directory:
        compressed = Path(directory) / "checkpoint.tar.gz"
        subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                        "--max-output", str(MAX_CHECKPOINT_BYTES), "--output", str(compressed),
                        "--decrypt", str(archive)], input=(password + "\n").encode(), timeout=120, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        expected = f"screenshot_progress_{group}.json"
        record = None
        with tarfile.open(compressed, "r|gz") as bundle:
            for index, member in enumerate(bundle):
                if index >= MAX_CHECKPOINT_MEMBERS or member.offset_data + member.size > MAX_UNPACKED_BYTES:
                    raise ValueError("Checkpoint limit exceeded")
                if member.name.removeprefix("./") != expected:
                    continue
                if record is not None or not member.isfile() or not 0 < member.size <= MAX_COUNTER_BYTES:
                    raise ValueError("Invalid checkpoint member")
                with bundle.extractfile(member) as stream:
                    raw = json.load(stream, object_pairs_hook=unique_keys)
                if not isinstance(raw, dict) or type(raw.get("schema")) is not int or raw["schema"] != 1:
                    raise ValueError("Invalid checkpoint schema")
                record = capture_group(raw, group)
                if record is None:
                    raise ValueError("Invalid checkpoint counters")
        if record is None:
            raise ValueError("Missing checkpoint counters")
        return record


def totals(records):
    if not records:
        return None
    known = [r for r in records if r["database_status"] == "available"]
    # Empty groups cannot establish a zero count for a nonempty unreadable assignment.
    measurable = any(r["assigned"] for r in known) or all(r["assigned"] == 0 for r in records)
    return {
        "groups": len(records),
        "assigned": sum(r["assigned"] for r in records),
        "known_captured": sum(r["captured"] for r in known) if measurable else None,
        "known_failed": sum(r["failed"] for r in known) if measurable else None,
        "known_unconfirmed": sum(r["unconfirmed"] for r in known) if measurable else None,
        "known_without_record": sum(r["unrecorded"] for r in known) if measurable else None,
        "db_missing_groups": sum(r["database_status"] == "missing" for r in records),
        "db_unavailable_groups": sum(r["database_status"] == "unavailable" for r in records),
        "db_unknown_assigned": sum(r["assigned"] for r in records if r["database_status"] != "available"),
    }


def compare(progress, directory, password, temporary, reader=read_group):
    validated = recorded_capture_progress(progress)
    html = {r["group"]: r for r in validated["groups"]} if validated else {}
    checkpoints = {}
    matched, different, absent, invalid = [], [], [], []
    for group in CAPTURE_GROUPS:
        folder = directory / f"screenshot-checkpoint-{group}"
        archive = folder / f"screenshot_checkpoint_{group}.tar.gz.gpg"
        if directory.is_symlink() or folder.is_symlink():
            invalid.append(group)
            continue
        if not archive.exists() and not archive.is_symlink():
            absent.append(group)
            continue
        try:
            record = reader(archive, group, password, temporary)
        except (OSError, EOFError, ValueError, RecursionError, subprocess.SubprocessError, tarfile.TarError):
            invalid.append(group)
            continue
        checkpoints[group] = record
        if group in html:
            if record == html[group]:
                matched.append(group)
            else:
                different.append(group)
    missing_html = [group for group in CAPTURE_GROUPS if group not in html]
    verdict = "different" if different else "matched" if len(matched) == len(CAPTURE_GROUPS) else "incomplete"
    return {"verdict": verdict, "expected": len(CAPTURE_GROUPS), "comparable": len(matched) + len(different),
            "matched": len(matched), "different": different, "missing_checkpoint": absent,
            "invalid_checkpoint": invalid, "missing_html": missing_html,
            "html": totals(html.values()), "checkpoints": totals(checkpoints.values())}


def publish(result):
    # Only validated counters and identifiers from the fixed set 00–19 leave this step.
    print("CHECKPOINT_COMPARISON " + json.dumps(result, separators=(",", ":")))
    names = {"matched": "전체 일치", "different": "불일치", "incomplete": "자료 부족"}
    lines = ["### 중간 저장본과 원본 HTML 비교", "",
             f"{names[result['verdict']]} · 비교 가능 {result['comparable']}/{result['expected']}개 · "
             f"일치 {result['matched']}개 · 불일치 {len(result['different'])}개"]
    labels = {"different": "불일치", "missing_checkpoint": "중간 저장본 없음",
              "invalid_checkpoint": "중간 저장본 검증 불가", "missing_html": "HTML 집계 없음 또는 검증 불가"}
    lines.extend(f"- {label} · {', '.join(result[key])}" for key, label in labels.items() if result[key])
    lines.extend(["", "| 자료 | 작업 | 배정 | 확인 성공 | 확인 실패 | DB 미확인 배정 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for label, key in (("원본 HTML", "html"), ("중간 저장본", "checkpoints")):
        values = result[key] or {}
        fields = ("groups", "assigned", "known_captured", "known_failed", "db_unknown_assigned")
        cells = [str(values[k]) if values.get(k) is not None else "미확인" for k in fields]
        lines.append("| " + " | ".join([label, *cells]) + " |")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")
    if result["verdict"] != "matched":
        print("::warning::중간 저장본 비교 결과를 작업 요약에서 확인하세요.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("checkpoints", type=Path)
    args = parser.parse_args()
    try:
        with TemporaryDirectory(prefix="report-saved-counters-") as temporary:
            password = os.environ["REPORT_PASSWORD"]
            source = select_html(args.archive, Path(temporary), password)
            progress = read_dashboard(source)[0].get("screenshotProgress")
            result = compare(progress, args.checkpoints, password, temporary)
        publish(result)
        return int(result["verdict"] == "different")
    except Exception:
        print("::error::원본 HTML과 촬영 중간 저장본을 비교할 수 없습니다. 갱신 보고서는 별도로 보관됩니다.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
