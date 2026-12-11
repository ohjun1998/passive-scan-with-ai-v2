"""Exercise report restoration with encrypted fixtures and a local artifact directory."""

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "restore_capture_groups.sh"
PASSWORD = "local-fixture"


@unittest.skipUnless(all(shutil.which(tool) for tool in ("bash", "tar", "gpg")), "requires bash, tar and gpg")
class RestoreCaptureGroupsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archives = self.root / "archives"
        self.checkpoints = self.root / "checkpoints"
        self.results = self.root / "results"
        self.summary = self.root / "summary"
        self.requests = self.root / "download-requests"
        self.archives.mkdir()
        self.checkpoints.mkdir()
        gpg_home = self.root / "gnupg"
        gpg_home.mkdir(mode=0o700)
        gh = self.root / "gh"
        gh.write_text("""#!/bin/sh
set -eu
[ "$1" = run ] && [ "$2" = download ] && [ "$3" = "$GITHUB_RUN_ID" ] || exit 2
shift 3
while [ "$#" -gt 0 ]; do
    case "$1" in
        --repo) [ "$2" = "$GITHUB_REPOSITORY" ] || exit 2 ;;
        --name) name=$2 ;;
        --dir) destination=$2 ;;
        *) exit 2 ;;
    esac
    shift 2
done
printf '%s\\n' "$name" >> "$DOWNLOAD_REQUESTS"
source="$CHECKPOINTS/screenshot_checkpoint_${name#screenshot-checkpoint-}.tar.gz.gpg"
[ -f "$source" ] || exit 1
mkdir -p "$destination"
cp "$source" "$destination/"
""", encoding="utf-8")
        gh.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        GNUPGHOME=str(gpg_home), REPORT_PASSWORD=PASSWORD, DOWNLOAD_REQUESTS=str(self.requests),
                        CHECKPOINTS=str(self.checkpoints), GITHUB_RUN_ID="42", GITHUB_REPOSITORY="test/fixture",
                        GITHUB_STEP_SUMMARY=str(self.summary))

    def encrypt(self, group, kind, include_manifest=True):
        if kind == "final":
            archive = self.archives / f"strike_results_{group}.tar.gz.gpg"
        else:
            archive = self.checkpoints / f"screenshot_checkpoint_{group}.tar.gz.gpg"
        fields = {"schema": 1, "group": group, "assigned": 1, "captured": 0, "failed": 0,
                  "unconfirmed": 0, "unrecorded": 1, "retried": 0,
                  "elapsed_seconds": 24 if kind == "final" else 12,
                  "batch_status": "completed", "database_status": "available"}
        files = {f"screenshot_progress_{group}.json": json.dumps(fields)}
        if include_manifest:
            files[f"screenshot_manifest_{group}.json"] = "{}"
        else:
            files[f"screenshot_errors_{group}.txt"] = "partial archive"
        stream = io.BytesIO()
        with tarfile.open(mode="w:gz", fileobj=stream) as bundle:
            for name, contents in files.items():
                data = contents.encode()
                member = tarfile.TarInfo(name)
                member.size = len(data)
                bundle.addfile(member, io.BytesIO(data))
        # Salted fixture encryption works in CI without starting a gpg-agent.
        subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", PASSWORD,
                        "--s2k-mode", "1", "--no-symkey-cache", "--no-autostart",
                        "--output", str(archive), "--symmetric"],
                       input=stream.getvalue(), capture_output=True, check=True, env=self.env)

    def restore(self):
        subprocess.run(["bash", str(SCRIPT), str(self.archives), str(self.results)],
                       capture_output=True, check=True, env=self.env)
        return self.summary.read_text(encoding="utf-8")

    def test_prefers_final_and_uses_checkpoint_when_final_is_missing_corrupt_or_incomplete(self):
        self.encrypt("00", "final")
        for group in ("00", "01", "02", "03"):
            self.encrypt(group, "checkpoint")
        (self.archives / "strike_results_01.tar.gz.gpg").write_bytes(b"truncated ciphertext")
        self.encrypt("03", "final", include_manifest=False)

        summary = self.restore()
        self.assertIn("최종 결과 1개, 중간 저장본 3개, 자료 없음 16개", summary)
        final = json.loads((self.results / "screenshot_progress_00.json").read_text())
        self.assertEqual(final["elapsed_seconds"], 24)
        self.assertNotIn("screenshot-checkpoint-00", self.requests.read_text().splitlines())
        self.assertFalse((self.results / "screenshot_errors_03.txt").exists())
        for group in ("01", "02", "03"):
            checkpoint = json.loads((self.results / f"screenshot_progress_{group}.json").read_text())
            self.assertEqual(checkpoint["elapsed_seconds"], 12)

    def test_missing_evidence_is_reported_for_every_group_without_inventing_capture_results(self):
        summary = self.restore()
        self.assertIn("최종 결과 0개, 중간 저장본 0개, 자료 없음 20개", summary)
        self.assertEqual(set(self.results.iterdir()), set())


if __name__ == "__main__":
    unittest.main()
