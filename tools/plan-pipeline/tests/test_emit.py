"""用隔离仓库运行真实 CLI，验证发布拒绝不触碰数据与草稿。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_validate import make_valid_plan


PIPELINE_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def repository(tmp_path):
    scripts = tmp_path / 'tools' / 'plan-pipeline'
    scripts.mkdir(parents=True)
    for name in ('emit.py', 'validate.py', 'corpus_root.py', 'jsfmt.js'):
        shutil.copy2(PIPELINE_DIR / name, scripts / name)
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'data-e.js').write_text('// 已有内容不可改变\n', encoding='utf-8')
    return tmp_path


def run_emit(repository, draft, *args):
    return subprocess.run(
        [sys.executable, str(repository / 'tools' / 'plan-pipeline' / 'emit.py'),
         '--draft', str(draft), *args],
        capture_output=True, text=True, encoding='utf-8', cwd=repository,
    )


@pytest.mark.parametrize('mutation', [
    lambda p: p.update(sources=[{'source': 'xhs', 'id': 'local-only'}]),
    lambda p: p['drive'].update(original_text='未公开的原文'),
    lambda p: p['itinerary'][0].update(source={'url': 'https://example.com'}),
    lambda p: p.update(emoji='https://example.com'),
], ids=['root-sources', 'nested-original-text', 'step-source', 'allowed-field-url'])
@pytest.mark.parametrize('mode', [(), ('--check',)], ids=['emit', 'check'])
def test_rejected_plan_does_not_write_files_or_change_status(repository, mutation, mode):
    plan = make_valid_plan()
    mutation(plan)
    draft = repository / 'candidate.draft.json'
    draft.write_text(json.dumps({'status': 'reviewed', 'plan': plan}), encoding='utf-8')
    data = repository / 'data' / 'data-e.js'
    data_before, draft_before = data.read_bytes(), draft.read_bytes()

    result = run_emit(repository, draft, *mode)

    assert result.returncode == 1, result.stderr
    assert 'FAIL' in result.stdout
    assert data.read_bytes() == data_before
    assert draft.read_bytes() == draft_before


def test_valid_plan_keeps_draft_sources_local_and_emits_idempotently(repository):
    draft = repository / 'candidate.draft.json'
    draft.write_text(json.dumps({
        'status': 'reviewed', 'plan': make_valid_plan(),
        'sources': [{'source': 'xhs', 'url': 'https://example.com/local-only'}],
    }), encoding='utf-8')

    result = run_emit(repository, draft)
    assert result.returncode == 0, result.stdout + result.stderr
    emitted = (repository / 'data' / 'data-e.js').read_bytes()
    assert b'local-only' not in emitted
    assert json.loads(draft.read_text(encoding='utf-8'))['status'] == 'emitted'

    repeated = run_emit(repository, draft)
    checked = run_emit(repository, draft, '--check')
    assert repeated.returncode == checked.returncode == 0
    assert (repository / 'data' / 'data-e.js').read_bytes() == emitted
