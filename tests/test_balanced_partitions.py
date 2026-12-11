"""Exercise the actual partition entry points with local fixture inputs."""
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import yaml


PROJECT = Path(__file__).resolve().parents[1]
COUNTS = (1, 19, 20, 21, 40, 187, 0)


class BalancedPartitionTests(unittest.TestCase):
    def assert_balanced(self, paths, expected):
        paths = sorted(paths)
        self.assertEqual(len(paths), 20)
        chunks = [path.read_text(encoding="utf-8").splitlines() for path in paths]
        size, remainder = divmod(len(expected), 20)
        self.assertEqual([len(chunk) for chunk in chunks],
                         [size + 1] * remainder + [size] * (20 - remainder))
        self.assertCountEqual([line for chunk in chunks for line in chunk], expected)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("split"), "GNU split and bash required")
    def test_domain_partition_balances_long_and_short_lines_and_clears_old_chunks(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for count in COUNTS:
                with self.subTest(count=count):
                    domains = [f"host{index}.example.test" for index in range(count // 2)]
                    domains += [f"host{index}.{'x' * 50}.example.test"
                                for index in range(count // 2, count)]
                    # Cover a final input record without a trailing newline.
                    (root / "targets.txt").write_text("\n".join(domains), encoding="utf-8")
                    subprocess.run(["bash", str(PROJECT / "subdomain_enum.sh"), "00"],
                                   cwd=root, check=True, capture_output=True, timeout=15)
                    self.assert_balanced(root.glob("split_targets_*"), domains)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("split"), "GNU split and bash required")
    def test_every_domain_reaches_exactly_one_worker_with_wildcard_tags_preserved(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            subfinder = bin_dir / "subfinder"
            subfinder.write_text(
                '#!/bin/sh\nprintf "api.%s\\n%s\\nnot%s\\nother.example.test\\n" "$2" "$2" "$2"\n',
                encoding="utf-8")
            subfinder.chmod(0o755)
            env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
            domains = [f"host{index}.example.test" for index in range(21)]
            domains += ["*.one.example.test", "*.two.example.test", "one.example.test"]
            (root / "targets.txt").write_text("\n".join(domains) + "\n", encoding="utf-8")
            for index in range(20):
                subprocess.run(["bash", str(PROJECT / "subdomain_enum.sh"), f"{index:02d}"],
                               cwd=root, env=env, check=True, capture_output=True, timeout=15)
                expected = []
                for domain in domains[index::20]:
                    if domain.startswith("*."):
                        host = domain[2:]
                        expected.append(f"wild_{host}:api.{host}")
                    else:
                        expected.append(f"{domain}:{domain}")
                output = root / "results" / f"discovered_subdomains_{index:02d}.txt"
                self.assertCountEqual(output.read_text().splitlines(), expected)

    def test_global_mixer_keeps_wildcard_apex_out_of_current_history_and_host_lists(self):
        # Execute only the offline mixer. No collector or HTTP client is invoked.
        for mode in ("collect", "full"):
            for include_apex in (False, True):
                with self.subTest(mode=mode, include_apex=include_apex), TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    results = root / "results"
                    results.mkdir()
                    targets = ["*.example.test"] + (["example.test"] if include_apex else [])
                    (root / "targets.txt").write_text("\n".join(targets) + "\n", encoding="utf-8")
                    (results / "wild_example.test_gau_00.txt").write_text(
                        "https://api.example.test/current\nhttps://example.test/current\n"
                        "https://notexample.test/current\nhttps://example.test.other/current\n",
                        encoding="utf-8")
                    (results / "wild_example.test_all_targets.txt").write_text(
                        "api.example.test\nexample.test\nnotexample.test\nexample.test.other\n",
                        encoding="utf-8")
                    if include_apex:
                        (results / "example.test_gau_00.txt").write_text(
                            "https://example.test/current\n", encoding="utf-8")
                    history = root / "previous_report"
                    history.mkdir()
                    with sqlite3.connect(history / "recon_history.db") as conn:
                        conn.execute("CREATE TABLE master_urls (url TEXT PRIMARY KEY)")
                        conn.executemany("INSERT INTO master_urls VALUES (?)", [
                            ("https://history.example.test/saved",), ("https://example.test/saved",),
                            ("https://notexample.test/saved",), ("https://example.test.other/saved",)])
                    subprocess.run([sys.executable, str(PROJECT / "global_mixer.py")], cwd=root,
                                   env=dict(os.environ, SCAN_MODE=mode), check=True,
                                   capture_output=True, timeout=15)
                    actual = [line for path in (root / "chunks").glob("chunk_*.txt")
                              for line in path.read_text(encoding="utf-8").splitlines()]
                    if mode == "collect":
                        expected = ["https://api.example.test/", "https://history.example.test/"]
                        if include_apex:
                            expected.append("https://example.test/")
                    else:
                        expected = ["https://api.example.test/current", "https://history.example.test/saved"]
                        if include_apex:
                            expected.extend(["https://example.test/current", "https://example.test/saved"])
                    self.assertCountEqual(actual, expected)

    def test_subdomain_mixer_balances_unique_tagged_records_and_clears_old_chunks(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "results"
            results.mkdir()
            for count in COUNTS:
                with self.subTest(count=count):
                    records = [f"wild_example.test:host{index}.example.test" for index in range(count)]
                    (results / "discovered_subdomains_00.txt").write_text(
                        "\n".join(records) + "\n", encoding="utf-8")
                    (results / "discovered_subdomains_19.txt").write_text(
                        "\n".join(reversed(records)) + "\n", encoding="utf-8")
                    subprocess.run([sys.executable, str(PROJECT / "subdomain_mixer.py")],
                                   cwd=root, check=True, capture_output=True, timeout=15)
                    self.assert_balanced((root / "balanced_targets").glob("targets_*.txt"), records)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("bash", "split", "shuf")),
                         "GNU split, shuf and bash required")
    def test_screenshot_workflow_balances_unique_urls_with_different_lengths(self):
        workflow = yaml.safe_load((PROJECT / ".github/workflows/passive_recon.yml").read_text())
        step = next(step["run"] for step in workflow["jobs"]["live-url-mixer"]["steps"]
                    if "global_live_urls.txt" in step.get("run", ""))
        # Start after decryption and run the real aggregation/shuffle/split commands.
        commands = step[step.index("cat httpx_raw/clean_live_"):]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "httpx_raw"
            raw.mkdir()
            for count in COUNTS:
                with self.subTest(count=count):
                    urls = [f"https://example.test/{index}" for index in range(count // 2)]
                    urls += [f"https://example.test/{index}/{'x' * 250}"
                             for index in range(count // 2, count)]
                    for index, part in enumerate((urls[::2], urls[1::2], urls[:3])):
                        (raw / f"clean_live_{index:02d}.txt").write_text(
                            "".join(url + "\n" for url in part), encoding="utf-8")
                    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", commands],
                                   cwd=root, check=True, capture_output=True, timeout=15)
                    self.assert_balanced((root / "balanced_chunks").glob("live_chunk_*"), urls)


if __name__ == "__main__":
    unittest.main()
