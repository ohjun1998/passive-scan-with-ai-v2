import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import yaml

from early_report import build, extract_records
from report_codec import unpack_document


ROOT = Path(__file__).resolve().parents[1]


def write_shard(path, records):
    with tarfile.open(path, 'w:gz') as archive:
        for name, contents in records.items():
            data = contents.encode('utf-8')
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


class EarlyReportTests(unittest.TestCase):
    def test_workflow_can_publish_before_screenshots_complete(self):
        jobs = yaml.safe_load((ROOT / '.github/workflows/passive_recon.yml').read_text())['jobs']
        job = jobs['basic-report']
        self.assertEqual(set(job['needs']), {'global-mixer', 'httpx-live-probe'})
        self.assertIn('inputs.screenshots', job['if'])
        steps = job['steps']
        self.assertEqual({step['with']['pattern'] for step in steps if 'download-artifact' in step.get('uses', '')},
                         {'node-results-*', 'httpx-results-*'})
        builder = next(step for step in steps if 'early_report.py' in step.get('run', ''))
        self.assertEqual(builder['env']['REPORT_SCREENSHOT_PHASE'], 'collecting')
        self.assertIn('needs.global-mixer.outputs.assigned_urls', builder['env']['REPORT_ASSIGNED_URLS'])
        upload = next(step['with'] for step in steps if 'upload-artifact' in step.get('uses', ''))
        self.assertEqual(upload['path'].rsplit('/', 1)[-1], 'passive_recon_basic_secured.zip')
        self.assertNotIn('basic-report', jobs['excel-reporter']['needs'])

    def test_flat_allowlist_rejects_indirection_and_ignores_private_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selected = 'httpx_results_00.json'
            source = root / 'input.tar.gz'
            write_shard(source, {'./' + selected: '{}', '../bad': 'bad', 'unneeded/other': 'bad'})
            self.assertEqual(extract_records(source, root, {selected}), {selected})
            self.assertEqual({item.name for item in root.iterdir()}, {source.name, selected})
            (root / selected).unlink()
            with tarfile.open(source, 'w:gz') as archive:
                link = tarfile.TarInfo(selected)
                link.type = tarfile.SYMTYPE
                link.linkname = '../private'
                archive.addfile(link)
            with self.assertRaises(ValueError):
                extract_records(source, root, {selected})

    @unittest.skipUnless(shutil.which('gpg') and shutil.which('zip'), 'Requires GPG and zip')
    def test_encrypted_collector_artifacts_to_readable_offline_html(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / 'input'
            artifacts.mkdir()
            home = root / 'gnupg'
            home.mkdir(mode=0o700)
            url = 'https://app.example.test/docs'
            entries = {
                'node_results_00': {'./wild_example.test_gau_00.txt': url + '\n',
                                    './wild_example.test_waybackurls_00.txt': url + '\n',
                                    './wild_example.test_trufflehog_00.txt': 'private-material-unrelated'},
                'httpx_node_00': {'./httpx_results_00.json': '{"url":"' + url + '","status_code":204}\n'},
            }
            with patch.dict(os.environ, GNUPGHOME=str(home), REPORT_SCREENSHOT_PHASE='collecting'):
                for stem, records in entries.items():
                    archive = root / 'input.tar.gz'
                    write_shard(archive, records)
                    subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback', '--passphrase-fd', '0',
                                    '--symmetric', '--s2k-count', '65536', '--cipher-algo', 'AES256', '--output',
                                    str(artifacts / (stem + '.tar.gz.gpg')), str(archive)],
                                   input=b'test-only\n', stderr=subprocess.DEVNULL, check=True)
                output = root / 'public' / 'download.zip'
                with patch('socket.socket.connect', side_effect=AssertionError('unexpected network request')):
                    build(artifacts, output, '*.example.test', 'test-only', groups=1)
                self.assertEqual(list(output.parent.iterdir()), [output])
                with ZipFile(output) as bundle:
                    member, = bundle.infolist()
                    self.assertTrue(member.flag_bits & 1)
                    self.assertTrue(member.filename.endswith('.html'))
                    document = bundle.read(member, pwd=b'test-only').decode()
                self.assertNotIn('private-material-unrelated', document)
                run, = unpack_document(document)['runs']
                row, = run['urls']
                self.assertEqual(row[:2], [url, 'app.example.test'])
                self.assertIn('204', row[2])
                self.assertIn('GAU', row[4])
                self.assertIn('Waybackurls', row[4])
                self.assertEqual(run['responseStatusCounts'], {'204': 1})
                self.assertEqual(run['reportStage'], 'preliminary')
                (artifacts / 'node_results_00.tar.gz.gpg').unlink()
                with self.assertRaises(subprocess.CalledProcessError):
                    build(artifacts, root / 'missing.zip', '*.example.test', 'test-only', groups=1)
                self.assertFalse((root / 'missing.zip').exists())


if __name__ == '__main__':
    unittest.main()
