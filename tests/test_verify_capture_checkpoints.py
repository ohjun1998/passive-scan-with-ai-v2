from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import verify_capture_checkpoints as verify
from report_screenshots import CAPTURE_GROUPS, capture_group


def raw(group, status="available"):
    available = status == "available"
    return dict(schema=1, group=group, assigned=100, captured=50 if available else 0,
                failed=1 if available else 0, unconfirmed=0, unrecorded=49 if available else 100,
                retried=0, elapsed_seconds=600, batch_status="timed_out", database_status=status)


class CheckpointVerificationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.rows = {group: raw(group, {"04": "unavailable", "16": "missing"}.get(group, "available"))
                     for group in CAPTURE_GROUPS}
        self.progress = dict(schema=1, expectedGroups=20,
                             groups=[capture_group(row, group) for group, row in self.rows.items()])
        for group in CAPTURE_GROUPS:
            file = self.archive(group)
            file.parent.mkdir()
            file.touch()

    def archive(self, group):
        return self.root / f"screenshot-checkpoint-{group}" / f"screenshot_checkpoint_{group}.tar.gz.gpg"

    def reader(self, archive, group, password, directory):
        record = self.rows[group]
        if record is None:
            raise ValueError("invalid data")
        return capture_group(record, group)

    def test_exact_comparison_and_unreadable_groups(self):
        result = verify.compare(self.progress, self.root, "", self.root, self.reader)
        self.assertEqual((result["verdict"], result["comparable"], result["matched"]), ("matched", 20, 20))
        self.assertEqual(result["checkpoints"], result["html"])
        self.assertEqual(result["html"]["known_captured"], 900)
        self.assertEqual(result["html"]["db_unknown_assigned"], 200)
        self.assertEqual(result["html"]["db_unavailable_groups"], 1)
        unknown = raw("00", "missing")
        self.assertIsNone(verify.totals([unknown])["known_captured"])
        empty = dict(raw("01", "available"), assigned=0, captured=0, failed=0, unrecorded=0, batch_status="empty")
        self.assertEqual(verify.totals([empty])["known_captured"], 0)
        self.assertIsNone(verify.totals([empty, unknown])["known_captured"])
        self.assertIsNone(verify.totals([empty, unknown])["known_failed"])

    def test_status_duration_and_missing_are_not_reported_as_matches(self):
        self.rows["00"]["elapsed_seconds"] = 12
        self.rows["01"]["batch_status"] = "error"
        self.rows["02"] = None
        self.archive("03").unlink()
        self.progress["groups"].pop()
        result = verify.compare(self.progress, self.root, "", self.root, self.reader)
        self.assertEqual((result["verdict"], result["comparable"], result["matched"]), ("different", 17, 15))
        self.assertEqual(result["different"], ["00", "01"])
        self.assertEqual(result["invalid_checkpoint"], ["02"])
        self.assertEqual(result["missing_checkpoint"], ["03"])
        self.assertEqual(result["missing_html"], ["19"])

    def test_no_material_is_incomplete_and_summary_suppresses_source_data(self):
        result = verify.compare(None, self.root / "expired", "PRIVATE", self.root, self.reader)
        self.assertEqual((result["verdict"], result["comparable"]), ("incomplete", 0))
        self.assertIsNone(result["html"])
        self.assertIsNone(result["checkpoints"])
        summary, captured = self.root / "summary.md", StringIO()
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}), redirect_stdout(captured):
            verify.publish(result)
        self.assertIn("미확인", summary.read_text())
        self.assertNotIn("PRIVATE", captured.getvalue())

    @unittest.skipUnless(shutil.which("gpg"), "GnuPG required")
    def test_authenticates_tar_and_reads_only_fixed_progress_json(self):
        group = "00"
        checkpoint = self.archive(group)
        gnupghome = self.root / "gnupg"
        gnupghome.mkdir(mode=0o700)
        (gnupghome / "gpg.conf").write_text("s2k-count 65011712\nno-symkey-cache\n")
        for member_kind in ("regular", "duplicate", "symlink", "foreign-group"):
            stream = BytesIO()
            with tarfile.open(fileobj=stream, mode="w:gz") as bundle:
                private = tarfile.TarInfo("../sentinel")
                bundle.addfile(private, BytesIO())
                member = tarfile.TarInfo("screenshot_progress_00.json")
                if member_kind == "symlink":
                    member.type = tarfile.SYMTYPE
                    member.linkname = "../sentinel"
                content = json.dumps(raw("01" if member_kind == "foreign-group" else group)).encode()
                member.size = len(content) if member_kind != "symlink" else 0
                bundle.addfile(member, BytesIO(content))
                if member_kind == "duplicate":
                    bundle.addfile(member, BytesIO(content))
            with self.subTest(kind=member_kind), patch.dict(os.environ, {"GNUPGHOME": str(gnupghome)}):
                subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", "test",
                                "--output", str(checkpoint), "--symmetric"], input=stream.getvalue(),
                               capture_output=True, check=True)
                if member_kind == "regular":
                    self.assertEqual(verify.read_group(checkpoint, group, "test", self.root), capture_group(raw(group), group))
                    with self.assertRaises(subprocess.CalledProcessError):
                        verify.read_group(checkpoint, group, "incorrect", self.root)
                else:
                    with self.assertRaises(ValueError):
                        verify.read_group(checkpoint, group, "test", self.root)
            self.assertFalse((self.root / "sentinel").exists())
