import sqlite3
import sys
from contextlib import closing

import pytest

from problem_solving_engine import cli, doctor
from problem_solving_engine.execution_guard import execution_guard
from problem_solving_engine.store import TaskStore


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    for key in ('PSE_AGENT_API_TOKEN', 'PSE_LLM_ESCALATION_MODEL', 'LLM_ESCALATION_MODEL',
                'AZURE_OPENAI_ESCALATION_DEPLOYMENT'):
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        'PSE_DB_PATH': str(tmp_path / 'missing' / 'state.db'),
        'PSE_LLM_MODEL': 'azure/fixture', 'PSE_LLM_AUTH_MODE': 'api_key',
        'AZURE_OPENAI_ENDPOINT': 'https://offline.example.test',
        'AZURE_OPENAI_API_KEY': 'synthetic-sensitive-marker', 'LLM_TIMEOUT_SECONDS': '10',
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr('problem_solving_engine.config.load_dotenv', lambda: False)
    monkeypatch.setattr(doctor, 'find_dotenv', lambda: '')
    monkeypatch.setattr(doctor, '_import_sdk', lambda _: True)


@pytest.mark.parametrize(('mode', 'code'), [('cli', 0), ('api', 1)])
def test_cli_readiness_without_database_creation(monkeypatch, tmp_path, capsys, mode, code):
    monkeypatch.setattr(sys, 'argv', ['ps-engine', 'doctor', '--mode', mode])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == code
    out = capsys.readouterr().out
    assert ('FAIL api token' in out) == (mode == 'api')
    assert 'Database absent' in out and 'SKIP Azure connectivity' in out
    assert 'executor lock' in out and 'synthetic-sensitive-marker' not in out
    assert not (tmp_path / 'missing').exists()


def test_invalid_config_is_redacted(monkeypatch, capsys):
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS', 'synthetic-sensitive-marker')
    assert doctor.run_doctor('cli') == 1
    output = capsys.readouterr().out
    assert 'FAIL configuration' in output and 'synthetic-sensitive-marker' not in output


def test_database_inspection_is_read_only(tmp_path):
    path = tmp_path / 'existing.db'
    TaskStore(path)
    before = path.read_bytes()
    assert doctor._database(path)[0] == 'OK'
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]
    sidecar = tmp_path / 'existing.db-wal'
    sidecar.touch()
    assert doctor._database(path)[0] == 'SKIP'
    assert list(sorted(tmp_path.iterdir())) == [path, sidecar]
    bad = tmp_path / 'bad.db'
    with closing(sqlite3.connect(bad)) as con:
        con.execute('CREATE TABLE tasks(task_id TEXT)')
    assert doctor._database(bad)[0] == 'FAIL'


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux execution lock')
def test_lock_state(monkeypatch, tmp_path, capsys):
    db = tmp_path / 'state.db'
    monkeypatch.setenv('PSE_DB_PATH', str(db))
    with execution_guard(db):
        assert doctor.run_doctor('cli') == 0
        assert 'WARN executor lock' in capsys.readouterr().out
    assert doctor.run_doctor('cli') == 0
    assert 'OK   executor lock' in capsys.readouterr().out
    assert not db.exists()


def test_bad_provider_not_exposed(monkeypatch, capsys):
    monkeypatch.setenv('AZURE_OPENAI_ENDPOINT', 'https://synthetic-sensitive-marker@example.test')
    assert doctor.run_doctor('cli') == 1
    out = capsys.readouterr().out
    assert 'FAIL primary' in out and 'synthetic-sensitive-marker' not in out
