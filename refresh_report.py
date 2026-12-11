"""Refresh the viewer of an existing encrypted report; never collect new records."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


WORKFLOW = ".github/workflows/passive_recon.yml"
ARTIFACT = "passive-recon-master-report-secured"
INNER_ZIP = "passive_recon_report_secured.zip"
MAX_SOURCE_ARCHIVE = 2 * 1024 * 1024 * 1024
MAX_OUTPUT_ARCHIVE = 1024 * 1024 * 1024
MAX_HTML = 256 * 1024 * 1024
MAX_OUTPUT_HTML = 512 * 1024 * 1024
MAX_MEMBERS = 20_000


def numeric_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value, flags=re.ASCII):
        raise ValueError("Invalid numeric identifier")
    return int(value)


def github_json(route):
    result = subprocess.run(["gh", "api", route], check=True, timeout=25, capture_output=True)
    return json.loads(result.stdout)


def trusted_run(repo, repository_id, run_id, current_run_id, get=github_json, *, conclusions=("success", "failure")):
    """Accept only this repository's completed, manually dispatched main recon run."""
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or any(part in (".", "..") for part in repo.split("/"))
            or run_id == current_run_id):
        raise ValueError("Invalid source run")
    workflow = get(f"repos/{repo}/actions/workflows/passive_recon.yml")
    run = get(f"repos/{repo}/actions/runs/{run_id}")
    if (workflow.get("path") != WORKFLOW or type(workflow.get("id")) is not int
            or run.get("id") != run_id or run.get("workflow_id") != workflow["id"]
            or run.get("path") != WORKFLOW or run.get("head_branch") != "main"
            or run.get("event") != "workflow_dispatch" or run.get("pull_requests") != []
            or run.get("status") != "completed" or run.get("conclusion") not in conclusions
            or not re.fullmatch(r"[0-9a-f]{40}", run.get("head_sha", ""))
            or any(run.get(key, {}).get("id") != repository_id
                   or run.get(key, {}).get("full_name", "").casefold() != repo.casefold()
                   for key in ("repository", "head_repository"))):
        raise ValueError("Untrusted source run")
    return run


def trusted_artifact(repo, repository_id, run_id, current_run_id, get=github_json):
    run = trusted_run(repo, repository_id, run_id, current_run_id, get)
    response = get(f"repos/{repo}/actions/runs/{run_id}/artifacts?name={ARTIFACT}&per_page=2")
    selected = response.get("artifacts")
    if (type(response.get("total_count")) is not int or response["total_count"] != 1
            or not isinstance(selected, list) or len(selected) != 1):
        raise ValueError("Expected one final artifact")
    artifact = selected[0]
    origin = artifact.get("workflow_run", {})
    if (artifact.get("name") != ARTIFACT or artifact.get("expired") is not False
            or type(artifact.get("id")) is not int or artifact["id"] <= 0
            or type(artifact.get("size_in_bytes")) is not int or not 0 < artifact["size_in_bytes"] <= MAX_SOURCE_ARCHIVE
            or origin.get("id") != run_id or origin.get("repository_id") != repository_id
            or origin.get("head_repository_id") != repository_id or origin.get("head_branch") != "main"
            or origin.get("head_sha") != run["head_sha"]):
        raise ValueError("Invalid final artifact")
    return artifact["id"]


def copy_member(bundle, member, destination, limit, password=None):
    mode = member.external_attr >> 16
    if (member.is_dir() or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
            or not 0 < member.file_size <= limit):
        raise ValueError("Unsupported archive member")
    copied = 0
    with bundle.open(member, pwd=password) as source, destination.open("xb") as output:
        while block := source.read(1024 * 1024):
            copied += len(block)
            if copied > limit:
                raise ValueError("Archive member limit exceeded")
            output.write(block)
    if copied != member.file_size:
        raise ValueError("Incomplete archive member")


def select_html(archive, stage, password, *, wrapped=True):
    """Read only one supported HTML member, optionally through the Actions ZIP wrapper."""
    from local_run import REPORT_NAME

    if archive.is_symlink() or not archive.is_file() or not 0 < archive.stat().st_size <= MAX_SOURCE_ARCHIVE:
        raise ValueError("Unsupported archive")
    with ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > MAX_MEMBERS:
            raise ValueError("Too many archive members")
        reports = [member for member in members if REPORT_NAME.fullmatch(member.filename)
                   and member.filename.lower().endswith(".html")]
        if not reports:
            inner = [member for member in members if member.filename == INNER_ZIP]
            if not wrapped or len(inner) != 1:
                raise ValueError("Supported HTML report unavailable")
            nested = stage / "source.zip"
            copy_member(bundle, inner[0], nested, MAX_SOURCE_ARCHIVE)
            return select_html(nested, stage, password, wrapped=False)
        selected = max(reports, key=lambda member: member.filename)
        if sum(member.filename == selected.filename for member in members) != 1 or not selected.flag_bits & 1:
            raise ValueError("Expected one encrypted HTML member")
        destination = stage / selected.filename
        copy_member(bundle, selected, destination, MAX_HTML, password.encode())
        return destination


def refresh(archive, output, password):
    """Create a new encrypted ZIP containing only the refreshed HTML."""
    if not password or "\x00" in password or output.exists() or output.is_symlink():
        raise ValueError("Missing password or unavailable output")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="report-refresh-", dir=output.parent) as temporary:
        stage = Path(temporary)
        source = select_html(archive, stage, password)
        # Use the existing offline import path. Never run a model, collector, or browser.
        from local_run import run

        with open(os.devnull, "w") as quiet, redirect_stdout(quiet), redirect_stderr(quiet):
            refreshed = run(source, stage / "rendered", ai=False)
        if not 0 < refreshed.stat().st_size <= MAX_OUTPUT_HTML:
            raise ValueError("Refreshed report limit exceeded")
        encrypted = stage / "refreshed.zip"
        packaged = stage / "package"
        packaged.mkdir(mode=0o700)
        shutil.copyfile(refreshed, packaged / source.name)
        # Info-ZIP matches the original archive format. Suppress filenames and
        # all subprocess diagnostics: they may contain report data or the password.
        subprocess.run(["zip", "-q", "-P", password, str(encrypted.resolve()), source.name],
                       cwd=packaged, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not 0 < encrypted.stat().st_size <= MAX_OUTPUT_ARCHIVE:
            raise ValueError("Encrypted output limit exceeded")
        with ZipFile(encrypted) as bundle:
            members = bundle.infolist()
            if len(members) != 1 or members[0].filename != source.name or not members[0].flag_bits & 1:
                raise ValueError("Encrypted output validation failed")
            bundle.setpassword(password.encode())
            if bundle.testzip() is not None:
                raise ValueError("Encrypted output validation failed")
        encrypted.chmod(0o600)
        encrypted.replace(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description="저장된 암호 보고서의 HTML 뷰어를 갱신합니다.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    refresh_parser = commands.add_parser("refresh")
    refresh_parser.add_argument("--input", required=True, type=Path)
    refresh_parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            if (os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
                    or os.environ.get("GITHUB_REF") != "refs/heads/main"):
                raise ValueError("Untrusted refresh invocation")
            run_id = numeric_id(os.environ["SOURCE_RUN_ID"])
            artifact_id = trusted_artifact(os.environ["GITHUB_REPOSITORY"],
                                           numeric_id(os.environ["GITHUB_REPOSITORY_ID"]), run_id,
                                           numeric_id(os.environ["GITHUB_RUN_ID"]))
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
                stream.write(f"run_id={run_id}\nartifact_id={artifact_id}\n")
            print("원본 실행과 최종 암호 ZIP을 확인했습니다.")
        else:
            refresh(args.input, args.output, os.environ.get("REPORT_PASSWORD", ""))
            print("저장된 HTML의 뷰어 갱신과 암호화를 완료했습니다.")
    except Exception:
        # Do not include exception text, archive names, API responses, or input data.
        message = ("main의 완료된 수동 실행과 최종 암호 ZIP을 확인할 수 없습니다."
                   if args.command == "validate" else
                   "보고서를 갱신하지 못했습니다. 암호, 지원 HTML 형식, 파일 크기 제한을 확인하세요.")
        print("::error::" + message)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
