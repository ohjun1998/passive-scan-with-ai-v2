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
from recovery_source import source_outputs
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
    def test_compact_final_delivers_only_the_encrypted_final_html(self):
        jobs = yaml.safe_load((ROOT / '.github/workflows/passive_recon.yml').read_text())['jobs']
        steps = jobs['excel-reporter']['steps']
        package = next(s for s in steps if s.get('id') == 'compact_package')
        upload = next(s for s in steps if s.get('id') == 'compact_report')
        self.assertIn('inputs.screenshots', package['if'])
        self.assertEqual(upload['with']['path'], '${{ runner.temp }}/final_dashboard_secured.zip')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reports = root / 'reports'
            reports.mkdir()
            single = reports / 'passive_recon_report_20261211_1200.html'
            single.write_bytes(b'<p>Final coverage</p>')
            (reports / 'diagnostics.log').write_bytes(b'diagnostic fixture')
            env = dict(os.environ, RUNNER_TEMP=tmp, REPORT_PASSWORD='fixture-only')
            command = ['bash', '-euo', 'pipefail', '-c', package['run']]
            subprocess.run(command, cwd=root, env=env, check=True)
            out = root / 'final_dashboard_secured.zip'
            with ZipFile(out) as stored:
                entry, = stored.infolist()
                self.assertEqual(entry.filename, single.name)
                self.assertTrue(entry.flag_bits & 1)
                self.assertEqual(stored.read(entry, pwd=b'fixture-only'), single.read_bytes())
            out.unlink()
            (reports / 'passive_recon_report_20261211_1215.html').write_bytes(b'ambiguous')
            self.assertNotEqual(subprocess.run(command, cwd=root, env=env).returncode, 0)
            self.assertFalse(out.exists())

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

    def test_recovery_uses_validated_original_run_and_scopes(self):
        steps = yaml.safe_load((ROOT / '.github/workflows/recover-basic-report.yml').read_text())['jobs']['recover']['steps']
        downloads = [s['with'] for s in steps if 'download-artifact' in s.get('uses', '')]
        self.assertEqual({s['pattern'] for s in downloads}, {'node-results-*', 'httpx-results-*'})
        self.assertTrue(all(s['run-id'] == '${{ steps.source.outputs.run_id }}' for s in downloads))
        builder = next(s for s in steps if 'early_report.py' in s.get('run', ''))
        self.assertIn('--archived-scope', builder['run'])
        self.assertNotIn('TARGET_DOMAINS', builder['env'])
        self.assertEqual(builder['env']['REPORT_SCREENSHOT_PHASE'], 'recovered')
        env = dict(GITHUB_REF='refs/heads/main', GITHUB_EVENT_NAME='workflow_dispatch', SOURCE_RUN_ID='23',
                   GITHUB_REPOSITORY='owner/proj', GITHUB_REPOSITORY_ID='42', GITHUB_RUN_ID='75')
        workflow = dict(path='.github/workflows/passive_recon.yml', id=7)
        repo = dict(id=42, full_name='owner/proj')
        run = dict(workflow_id=7, path=workflow['path'], id=23, run_number=3, repository=repo, head_repository=repo,
                   head_branch='main', head_sha='a'*40, event='workflow_dispatch', pull_requests=[], status='completed',
                   conclusion='cancelled', created_at='2026-12-11T14:00:57Z')
        def fetch(route):
            return workflow if route.endswith('passive_recon.yml') else run
        self.assertEqual(source_outputs(env, fetch)['run_id'], 23)
        for invalid in ['3;ls', '023', '１２３', '../23']:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                source_outputs({**env, 'SOURCE_RUN_ID': invalid}, fetch)
        run['head_repository'] = dict(id=43, full_name='fork/proj')
        with self.assertRaises(ValueError):
            source_outputs(env, fetch)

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
                recovered = root / 'recovered.zip'
                origin = dict(REPORT_SCREENSHOT_PHASE='recovered', REPORT_SOURCE_RUN_ID='123456',
                              REPORT_SOURCE_RUN_NUMBER='3', REPORT_SOURCE_HEAD_SHA='a' * 40,
                              REPORT_SOURCE_CREATED_AT='2026-12-11T14:00:57Z', REPORT_SOURCE_CONCLUSION='cancelled',
                              GITHUB_RUN_NUMBER='1')
                with patch.dict(os.environ, origin), patch('socket.socket.connect', side_effect=AssertionError):
                    build(artifacts, recovered, 'unrelated.test', 'test-only', groups=1, archived_scope=True)
                with ZipFile(recovered) as bundle:
                    recovered_run, = unpack_document(bundle.read(bundle.namelist()[0], pwd=b'test-only').decode())['runs']
                self.assertEqual(recovered_run['reportStage'], 'recovered')
                self.assertEqual(recovered_run['runId'], 3)
                self.assertEqual(recovered_run['generated'], origin['REPORT_SOURCE_CREATED_AT'])
                self.assertEqual(recovered_run['recoverySource']['runId'], '123456')
                self.assertEqual(recovered_run['recoverySource']['conclusion'], 'cancelled')
                self.assertEqual(recovered_run['scope'], ['*.example.test'])
                self.assertEqual(recovered_run['urls'][0][0], url)
                (artifacts / 'node_results_00.tar.gz.gpg').unlink()
                with self.assertRaises(subprocess.CalledProcessError):
                    build(artifacts, root / 'missing.zip', '*.example.test', 'test-only', groups=1)
                self.assertFalse((root / 'missing.zip').exists())


if __name__ == '__main__':
    unittest.main()
