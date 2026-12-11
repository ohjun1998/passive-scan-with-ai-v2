"""Report aggregate screenshot coverage from an existing local capture database."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit

from report_screenshots import export_manifest, last_capture_observation


def read_targets(path):
    return dict.fromkeys(line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def address_key(value):
    # Capture writers may spell the default port or root path explicitly.
    # Keep the original path, query and fragment for all other comparisons.
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            return None
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        return url.scheme, url.hostname, port, url.path or "/", url.query, url.fragment
    except ValueError:
        return None


def observe(targets, database):
    """Prefer a confirmed capture if a URL has more than one stored observation."""
    states = dict.fromkeys(targets, "unrecorded")
    if not database.is_file():
        return states, "missing"
    aliases = {}
    for target in targets:
        key = address_key(target)
        if key is not None:
            aliases[key] = target if key not in aliases else None
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)) as connection:
            rows = connection.execute("SELECT url, filename, failed FROM results")
            for url, filename, failed in rows:
                if url not in states:
                    url = aliases.get(address_key(url))
                if url is None or states[url] == "captured":
                    continue
                if failed == 0 and filename:
                    states[url] = "captured"
                elif failed == 1:
                    states[url] = "failed"
                elif states[url] == "unrecorded":
                    states[url] = "unconfirmed"
    except sqlite3.Error:
        return dict.fromkeys(targets, "unrecorded"), "unavailable"
    return states, "available"


def counters(states):
    counts = Counter(states.values())
    return {key: counts[key] for key in ("captured", "failed", "unconfirmed", "unrecorded")}


def progress_line(group, counts, database_status):
    total = sum(counts.values())
    return (f"[{group}] 할당 {total} · DB 기록 {total - counts['unrecorded']} · "
            f"성공 {counts['captured']} · 명시 실패 {counts['failed']} · "
            f"결과 미확정 {counts['unconfirmed']} · 기록 미확인 {counts['unrecorded']} · "
            f"DB {database_status}")


def observation_path(database, group):
    return database.with_name(f".{database.name}.observation-{group}.json")


def observation_key(group, targets):
    # Only the identity of the assigned set is needed locally; don't store its addresses.
    target_bytes = json.dumps(sorted(targets), ensure_ascii=False, separators=(",", ":")).encode()
    return {"group": group, "target_digest": sha256(target_bytes).hexdigest(),
            "run": os.environ.get("GITHUB_RUN_ID", ""), "attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "")}


def save_observation(path, key, counts, now):
    observation = {"observed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **counts}
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({"key": key, "observation": observation}, stream)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def previous_observation(path, key, assigned, elapsed, finished_at):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None
        saved = json.loads(raw)
        if not isinstance(saved, dict) or saved.get("key") != key:
            return None
        observation = last_capture_observation(saved.get("observation"), assigned)
        if observation is not None:
            stamp = datetime.strptime(observation["observed_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            age = (finished_at - stamp).total_seconds()
            # Bash SECONDS and the observation timestamp are both rounded to seconds.
            if 0 <= age <= elapsed + 2:
                return observation
    except (OSError, ValueError, RecursionError):
        pass
    return None


def watch(group, targets, database):
    previous = None
    last_change = "—"
    path = observation_path(database, group)
    path.unlink(missing_ok=True)
    key = observation_key(group, targets)
    while True:
        states, status = observe(targets, database)
        counts = counters(states)
        now = datetime.now(timezone.utc)
        if status == "available":
            try:
                save_observation(path, key, counts, now)
            except OSError:
                print(f"[{group}] 이전 관측 집계를 저장할 수 없습니다.", flush=True)
        if previous != (counts, status):
            previous = counts, status
            last_change = now.strftime("%H:%M:%S")
        print(f"{progress_line(group, counts, status)} · 마지막 집계 변경(UTC) {last_change}", flush=True)
        time.sleep(60)


def finish(group, targets, database, output, exit_code, elapsed):
    finished_at = datetime.now(timezone.utc)
    states, db_status = observe(targets, database)
    counts = counters(states)
    if not targets:
        batch_status = "empty"
    elif exit_code == 0:
        batch_status = "completed"
    elif exit_code == 124:
        batch_status = "timed_out"
    else:
        batch_status = "error"
    summary = dict(schema=1, group=group, assigned=len(targets), **counts, retried=0,
                   elapsed_seconds=elapsed, batch_status=batch_status, database_status=db_status)
    if db_status != "available" and targets:
        observation = previous_observation(observation_path(database, group), observation_key(group, targets),
                                           len(targets), elapsed, finished_at)
        if observation is not None:
            summary["last_observation"] = observation
    output.mkdir(parents=True, exist_ok=True)
    (output / f"screenshot_progress_{group}.json").write_text(json.dumps(summary), encoding="utf-8")
    with (output / f"missing_urls_{group}.txt").open("w", encoding="utf-8") as missing:
        for url, state in states.items():
            if state != "captured":
                missing.write(url + "\n")
    manifest = output / f"screenshot_manifest_{group}.json"
    try:
        export_manifest(database, manifest)
    except sqlite3.Error:
        # Images still form a usable checkpoint when the URL index cannot be read.
        manifest.write_text("{}", encoding="utf-8")
    print(progress_line(group, counts, db_status))
    print(f"[{group}] 일괄 촬영 종료 {batch_status} · 소요 {elapsed}초")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("watch", "finish"))
    parser.add_argument("--group", required=True, choices=tuple(f"{index:02d}" for index in range(20)))
    parser.add_argument("--targets", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=Path("gowitness.sqlite3"))
    parser.add_argument("--output", type=Path, default=Path("strike_out"))
    parser.add_argument("--exit-code", type=int)
    parser.add_argument("--elapsed", type=int)
    args = parser.parse_args()
    targets = read_targets(args.targets)
    if args.action == "watch":
        watch(args.group, targets, args.database)
    else:
        if args.exit_code is None or args.elapsed is None or args.elapsed < 0:
            parser.error("finish requires --exit-code and nonnegative --elapsed")
        finish(args.group, targets, args.database, args.output, args.exit_code, args.elapsed)


if __name__ == "__main__":
    main()
