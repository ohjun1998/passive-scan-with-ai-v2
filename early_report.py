"""Build the first encrypted HTML report from completed URL and HTTP artifacts."""
import argparse
from contextlib import redirect_stdout
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from domain_scope import repository_targets
from txt_to_excel import build_advanced_excel_report, get_safe_domain


def extract_records(archive, results, allowed):
    """Copy only the producer's expected flat files, never archive paths or links."""
    found = set()
    with tarfile.open(archive, 'r|gz') as bundle:
        for member in bundle:
            name = member.name.removeprefix('./')
            if name not in allowed:
                continue
            if not member.isfile() or name in found:
                raise ValueError('Invalid report input file')
            with bundle.extractfile(member) as source, (results / name).open('xb') as dest:
                shutil.copyfileobj(source, dest)
            found.add(name)
    return found


def build(artifacts, output, targets, password, *, groups=20):
    domains = repository_targets(targets)
    if not password:
        raise ValueError('Missing report password')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        work = Path(temporary)
        results = work / 'results'
        results.mkdir()
        (work / 'targets.txt').write_text('\n'.join(domains) + '\n', encoding='utf-8')
        archive = work / 'input.tar.gz'
        for index in range(groups):
            group = f'{index:02d}'
            sources = {f'{get_safe_domain(domain)}_{tool}_{group}.txt' for domain in domains
                       for tool in ('gau', 'waybackurls', 'katana', 'linkfinder', 'js_mapping')}
            http = f'httpx_results_{group}.json'
            for shard, names in [('node_results', sources), ('httpx_node', {http})]:
                encrypted = artifacts / f'{shard}_{group}.tar.gz.gpg'
                subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback', '--passphrase-fd', '0',
                                '--output', str(archive), '--decrypt', str(encrypted)],
                               input=(password + '\n').encode(), check=True, stderr=subprocess.DEVNULL)
                found = extract_records(archive, results, names)
                archive.unlink()
                if shard == 'httpx_node' and http not in found:
                    raise ValueError('Missing HTTP records')
        with open(os.devnull, 'w') as quiet, redirect_stdout(quiet):
            report = build_advanced_excel_report(include_excel=False, offline=True, workspace=work,
                                                 output_dir=work / 'report', load_mode='full', load_screenshots=True)
        secured = work / 'basic-report.zip'
        subprocess.run(['zip', '-qj', '-P', password, str(secured), str(report)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        secured.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifacts', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        build(args.artifacts, args.output, os.environ.get('TARGET_DOMAINS', ''), os.environ.get('REPORT_PASSWORD', ''))
    except Exception:
        # Command arguments and incoming filenames can contain passwords or private scope entries.
        print('기본 보고서를 생성하지 못했습니다. 수집 아티팩트와 보고서 암호를 확인하세요.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
