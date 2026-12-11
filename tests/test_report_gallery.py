import base64
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from report_gallery import build_gallery


class GalleryHTML(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.cards = []
        self.links = []
        self.feed(document)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "img" and "onclick" in attrs:
            self.cards.append(attrs)
        if tag == "a" and attrs.get("class") == "main-link":
            self.links.append(attrs["href"])


class ReportGalleryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.results = self.root / "results"
        self.captures = self.results / "screenshots"
        self.captures.mkdir(parents=True)
        self.gallery = self.root / "reports" / "screenshot_report"

    def build(self):
        build_gallery(self.results, self.gallery)
        document = (self.gallery / "index.html").read_text()
        return document, GalleryHTML(document)

    def test_portable_gallery_shares_one_copy_with_modal_and_deduplicates(self):
        name = "a&click's.png"
        pixels = b"fixture-image\x01"
        target = 'https://qa-unit.test/path?a=1&b="quoted"'
        (self.captures / name).write_bytes(pixels)
        (self.captures / "copy.jpg").write_bytes(pixels)
        (self.results / "screenshot_manifest_00.json").write_text(json.dumps({name: target}))

        document, parsed = self.build()
        encoded = base64.b64encode(pixels).decode("ascii")
        self.assertEqual(document.count(encoded), 1)
        self.assertEqual(parsed.cards[0]["src"], "data:image/png;base64," + encoded)
        self.assertEqual(parsed.cards[0]["alt"], Path(name).stem)
        self.assertEqual(parsed.links, [target])
        self.assertNotIn(target, document)
        self.assertIn("qa-unit.test", document)
        self.assertIn("images[currentIndex].src", document)
        self.assertIn("중복 이미지 1장", document)
        self.assertEqual([f.name for f in (self.gallery / "images").iterdir()], [name])

    def test_large_gallery_uses_relative_photo_files_for_all_cards(self):
        files = {"first capture.png": b"abcdef", "second.webp": b"ghijk"}
        for name, pixels in files.items():
            (self.captures / name).write_bytes(pixels)
        with patch("report_gallery.MAX_EMBEDDED_BYTES", 10):
            document, parsed = self.build()
        self.assertNotIn("data:image/", document)
        self.assertEqual([img["src"] for img in parsed.cards], ["images/first%20capture.png", "images/second.webp"])
        self.assertEqual(parsed.links, [img["src"] for img in parsed.cards])
        for name, pixels in files.items():
            self.assertEqual((self.gallery / "images" / name).read_bytes(), pixels)

    def test_legacy_recorded_links_and_safe_fallback_for_unknown_or_ambiguous_names(self):
        entries = {
            "https---a.test-last.png": "https://a.test/last",
            "https---b.test-p-q-u.png": "https://b.test/p?q=u",
            "https---c.test-file.png": "https://c.test/file",
            "https---d.test-f.png": "images/https---d.test-f.png",
            "javascript---anything.png": "images/javascript---anything.png",
        }
        for name in entries:
            (self.captures / name).write_bytes(name.encode())
        (self.results / "httpx_results_00.json").write_text(
            'invalid\n' + json.dumps({"status_code": 200, "url": "https://b.test/p?q=u"}) + '\n')
        (self.results / "gowitness_console_00.log").write_text('url="https://c.test/file"\n')
        (self.results / "screenshot_manifest_00.json").write_text(json.dumps({"https---d.test-f.png": None}))
        _, parsed = self.build()
        self.assertCountEqual(parsed.links, entries.values())

    def test_rebuild_drops_stale_copies_and_keeps_host_navigation_unambiguous(self):
        targets = {"a.jpg": "https://qa-unit.example.test/page", "b.jpg": "https://qa.unit-example.test/page"}
        for name in targets:
            (self.captures / name).write_bytes(name.encode())
        manifest = self.results / "screenshot_manifest_00.json"
        manifest.write_text(json.dumps(targets))
        document, _ = self.build()
        for host in ("qa-unit.example.test", "qa.unit-example.test"):
            self.assertEqual(document.count(f'id="{host}"'), 1)
            self.assertIn(f'href="#{host}"', document)
        (self.captures / "a.jpg").unlink()
        manifest.write_text(json.dumps({"b.jpg": targets["b.jpg"]}))
        self.build()
        self.assertEqual([path.name for path in (self.gallery / "images").iterdir()], ["b.jpg"])
        self.assertEqual(json.loads((self.gallery / "manifest.json").read_text()), {"b.jpg": targets["b.jpg"]})

    def test_empty_gallery_renders_and_does_not_follow_external_file_symlinks(self):
        sensitive = self.root / "unrelated.png"
        sensitive.write_bytes(b"external file")
        (self.captures / "link.png").symlink_to(sensitive)
        document, parsed = self.build()
        self.assertEqual(parsed.cards, [])
        self.assertNotIn("external file", document)
        self.assertTrue((self.gallery / "manifest.json").is_file())
