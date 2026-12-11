from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import local_run
from report_dashboard import read_dashboard


class ReportInputSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        self.results = self.workspace / "results"
        self.results.mkdir(parents=True)
        connection = patch("socket.socket.connect", side_effect=AssertionError("offline report made a request"))
        connection.start()
        self.addCleanup(connection.stop)

    def report(self, targets):
        (self.workspace / "targets.txt").write_text(targets, encoding="utf-8")
        path = local_run.run(self.workspace, self.root / "output")
        return read_dashboard(path)[0]

    def test_collector_name_in_hostname_does_not_change_provenance(self):
        host = "linkfinder.gau.waybackurls.katana.example.test"
        expected = {"linkfinder": "LinkFinder", "gau": "GAU", "waybackurls": "Waybackurls", "katana": "Katana"}
        for tool in expected:
            (self.results / f"{host}_{tool}_00.txt").write_text(f"https://{host}/{tool}\n", encoding="utf-8")
        run = self.report(host)
        self.assertEqual({row[0].rsplit("/", 1)[-1]: row[4] for row in run["urls"]}, expected)

    def test_wildcard_report_excludes_apex_and_unrelated_hosts(self):
        urls = ["https://example.test/apex", "https://app.example.test/guide",
                "https://docs.app.example.test/guide", "https://badexample.test/guide",
                "https://example.test.other.test/guide", "https://user:password@app.example.test/private"]
        (self.results / "wild_example.test_gau_00.txt").write_text("\n".join(urls), encoding="utf-8")
        run = self.report("*.example.test")
        self.assertEqual({row[0] for row in run["urls"]}, set(urls[1:3]))

    def test_separately_listed_apex_retains_its_own_records(self):
        (self.results / "wild_example.test_gau_00.txt").write_text(
            "https://example.test/apex\nhttps://app.example.test/guide\n", encoding="utf-8")
        (self.results / "example.test_gau_00.txt").write_text(
            "https://example.test/apex\nhttps://other.test/guide\n", encoding="utf-8")
        run = self.report("*.example.test\nexample.test")
        self.assertEqual({row[0] for row in run["urls"]},
                         {"https://example.test/apex", "https://app.example.test/guide"})


if __name__ == "__main__":
    unittest.main()
