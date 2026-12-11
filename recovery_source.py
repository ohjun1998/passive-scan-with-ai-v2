"""Check the provenance of an ended run before downloading its encrypted records."""
from datetime import datetime
import os
from pathlib import Path
import re

from refresh_report import github_json, numeric_id, trusted_run


def source_outputs(env, get=github_json):
    if env['GITHUB_REF'] != 'refs/heads/main' or env['GITHUB_EVENT_NAME'] != 'workflow_dispatch':
        raise ValueError('Unexpected dispatch')
    run_id = numeric_id(env['SOURCE_RUN_ID'])
    run = trusted_run(env['GITHUB_REPOSITORY'], numeric_id(env['GITHUB_REPOSITORY_ID']), run_id,
                      numeric_id(env['GITHUB_RUN_ID']), get, conclusions=('success', 'failure', 'cancelled', 'timed_out'))
    created = run['created_at']
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', created):
        raise ValueError('Invalid source timestamp')
    datetime.fromisoformat(created.replace('Z', '+00:00'))
    return {'run_id': run_id, 'run_number': numeric_id(str(run['run_number'])), 'created_at': created,
            'head_sha': run['head_sha'], 'conclusion': run['conclusion']}


if __name__ == '__main__':
    try:
        outputs = source_outputs(os.environ)
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as stream:
            for key, value in outputs.items():
                stream.write(f'{key}={value}\n')
    except Exception:
        raise SystemExit('원본 실행을 확인하지 못했습니다. main에서 종료된 수동 Passive Scan 실행의 숫자 ID를 확인하세요.')
