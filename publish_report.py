"""Archive one already generated HTML dashboard at the owner's private report site."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
import json
import mmap
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

from refresh_report import MAX_OUTPUT_HTML, copy_member, github_json, numeric_id, trusted_run
from report_codec import DATA_TAG


HOST = "passive-scan-report-archive.dhwns5285.chatgpt.site"
CHUNK_BYTES = 16 * 1024 * 1024
HTML_NAME = re.compile(r"passive_recon_report_[0-9]{8}_[0-9]{4}\.html")
REPOSITORY = "ohjun1998/passive-scan-with-ai-v2"


def utc(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Expected timezone-aware timestamp")
    return stamp.astimezone(timezone.utc)


def report_metadata(path, *, recovered_source=None):
    """Read the dashboard manifest only, keeping source timestamps across viewer refreshes."""
    if path.is_symlink() or not path.is_file() or not HTML_NAME.fullmatch(path.name):
        raise ValueError("Expected final dashboard")
    size = path.stat().st_size
    if not 0 < size <= MAX_OUTPUT_HTML:
        raise ValueError("Unsupported report size")
    with path.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
        tag = DATA_TAG.encode()
        offset = data.find(tag)
        if offset < 0:
            raise ValueError("Missing report manifest")
        start = offset + len(tag)
        end = data.find(b"</script>", start)
        if end < 0:
            raise ValueError("Incomplete report manifest")
        manifest = json.loads(data[start:end])
    if manifest.get("schema") != 2:
        raise ValueError("Expected a generated dashboard")
    head = manifest["runs"][0]["head"]
    if recovered_source is not None and (head.get("reportStage") != "recovered"
            or head.get("recoverySource", {}).get("runId") != recovered_source):
        raise ValueError("Mismatched recovered report")
    return size, utc(head["generated"]), head.get("runId")


@contextmanager
def report_file(path, encrypted):
    if not encrypted:
        yield path
        return
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing encrypted dashboard")
    with TemporaryDirectory(prefix="private-report-publish-") as temporary, ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) != 1 or not HTML_NAME.fullmatch(members[0].filename) or not members[0].flag_bits & 1:
            raise ValueError("Expected one encrypted dashboard")
        target = Path(temporary) / members[0].filename
        copy_member(archive, members[0], target, MAX_OUTPUT_HTML, os.environ["REPORT_PASSWORD"].encode())
        yield target


def report_id(env, generated, recorded_number, get=github_json):
    if (env.get("GITHUB_REPOSITORY") != REPOSITORY or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch"):
        raise ValueError("Unexpected publisher")
    publisher = numeric_id(env["GITHUB_RUN_ID"])
    attempt = numeric_id(env["GITHUB_RUN_ATTEMPT"])
    recovered = env.get("REPORT_ARCHIVE_RECOVERED") == "true"
    if recovered and not env.get("SOURCE_RUN_ID"):
        raise ValueError("Missing recovery source")
    if env.get("SOURCE_RUN_ID"):
        source = numeric_id(env["SOURCE_RUN_ID"])
        conclusions = ("success", "failure", "cancelled", "timed_out") if recovered else ("success", "failure")
        run = trusted_run(REPOSITORY, numeric_id(env["GITHUB_REPOSITORY_ID"]), source, publisher, get,
                          conclusions=conclusions)
        number = numeric_id(str(run["run_number"]))
        source_attempt = numeric_id(str(run["run_attempt"]))
        # A later rerun can retain a final artifact that was generated on an earlier attempt.
        while not recovered and utc(run["run_started_at"]) > generated and source_attempt > 1:
            source_attempt -= 1
            run = get(f"repos/{REPOSITORY}/actions/runs/{source}/attempts/{source_attempt}")
            if run.get("id") != source or run.get("run_attempt") != source_attempt:
                raise ValueError("Mismatched source attempt")
        if recovered:
            # Recovery reports contain the source run's creation time, even when jobs started later.
            if utc(run["created_at"]) != generated:
                raise ValueError("Mismatched recovery date")
        elif utc(run["run_started_at"]) > generated:
            raise ValueError("Dashboard predates source run")
    else:
        source = publisher
        number = numeric_id(env["GITHUB_RUN_NUMBER"])
        source_attempt = attempt
    if recorded_number is not None and (type(recorded_number) is not int or recorded_number != number):
        raise ValueError("Mismatched dashboard run number")
    key = f"{number}-{source}-{source_attempt}-{publisher}-{attempt}"
    if recovered:
        return key + "-r"
    host_index = env.get("REPORT_ARCHIVE_HOST_INDEX")
    if host_index is not None:
        if not re.fullmatch(r"0|[1-9][0-9]{0,2}", host_index) or int(host_index) >= 256:
            raise ValueError("Invalid matrix index")
        key += "-h" + host_index
    return key


class ArchiveError(Exception):
    pass


def post(path, data, headers, connection=HTTPSConnection, sleep=time.sleep):
    """Post to the fixed private origin. Never follow redirects or echo a response body."""
    for attempt in range(3):
        client = connection(HOST, timeout=45)
        try:
            client.request("POST", path, body=data, headers=headers)
            response = client.getresponse()
            if response.status in (200, 201, 204):
                raw = response.read(4097)
                if len(raw) > 4096:
                    raise ArchiveError("보관함 응답 형식을 확인하세요.")
                return raw
            if response.status not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise ArchiveError(f"보관함이 HTTP {response.status} 상태를 반환했습니다.")
        except (OSError, HTTPException):
            if attempt == 2:
                raise ArchiveError("보관함에 연결할 수 없습니다.") from None
        finally:
            client.close()
        sleep(2 ** attempt)


def publish(path, env, send=post, get=github_json):
    token = env["REPORT_ARCHIVE_TOKEN"]
    if not re.fullmatch(r"[!-~]{1,8192}", token):
        raise ValueError("Invalid site service credential")
    recovery_source = env.get("SOURCE_RUN_ID") if env.get("REPORT_ARCHIVE_RECOVERED") == "true" else None
    size, generated, recorded_number = report_metadata(path, recovered_source=recovery_source)
    key = report_id(env, generated, recorded_number, get)
    prefix = f"/api/reports/{key}"
    credentials = {"OAI-Sites-Authorization": "Bearer " + token}
    digests = []
    read_bytes = 0
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_BYTES):
            read_bytes += len(chunk)
            if read_bytes > size:
                raise ValueError("Report changed while uploading")
            digest = sha256(chunk).hexdigest()
            send(f"{prefix}/parts/{len(digests)}", chunk, {
                **credentials, "Content-Type": "application/octet-stream", "X-Chunk-Sha256": digest,
            })
            digests.append(digest)
    if read_bytes != size:
        raise ValueError("Report changed while uploading")
    metadata = {"generatedAt": generated.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "bytes": size, "parts": digests}
    response = json.loads(send(prefix + "/complete", json.dumps(metadata).encode(),
                               {**credentials, "Content-Type": "application/json"}))
    if response.get("id") != key or response.get("path") != "/reports/" + key:
        raise ArchiveError("보관함의 저장 확인을 받지 못했습니다.")
    return f"https://{HOST}/reports/{key}"


def summary(message):
    print(message)
    if dest := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(dest).open("a", encoding="utf-8") as output:
            output.write(message + "\n\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--encrypted", action="store_true")
    args = parser.parse_args(argv)
    if not os.environ.get("REPORT_ARCHIVE_TOKEN"):
        summary("비공개 보고서 보관 건너뜀 · REPORT_ARCHIVE_TOKEN 미설정")
        return 0
    try:
        with report_file(args.path, args.encrypted) as html:
            url = publish(html, os.environ)
    except Exception as error:
        # Only our fixed diagnostics are safe to include in repository-visible logs.
        reason = str(error) if isinstance(error, ArchiveError) else "보고서 파일과 실행 정보를 확인하세요."
        summary("비공개 보관 실패 · " + reason)
        print("::warning::비공개 사이트에 HTML을 보관하지 못했습니다.", file=sys.stderr)
        return 1
    summary(f"[비공개 보관함에서 HTML 보고서 열기]({url})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
