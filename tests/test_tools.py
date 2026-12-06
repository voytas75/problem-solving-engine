import sys
from pathlib import Path

import pytest

from problem_solving_engine.tools import ToolExecutionResult, build_default_registry


def test_read_text_file_and_path_traversal(tmp_path: Path) -> None:
    (tmp_path / "sample.txt").write_text("hello", encoding="utf-8")
    registry = build_default_registry(("python",), tmp_path, read_directory=tmp_path)
    assert registry.get("read_text_file").handler({"path": "sample.txt"}) == "hello"
    with pytest.raises(ValueError):
        registry.get("read_text_file").handler({"path": "../secret.txt"})


def test_input_boundaries(tmp_path: Path) -> None:
    inputs = tmp_path / 'inputs'
    inputs.mkdir()
    secret = tmp_path / 'secret.txt'
    secret.write_text('synthetic-secret', encoding='utf-8')
    (inputs / 'link.txt').symlink_to(secret)
    (inputs / '.env').write_text('synthetic-secret', encoding='utf-8')
    read = build_default_registry((), tmp_path, read_directory=inputs).get('read_text_file').handler
    for path in ('link.txt', '.env'):
        with pytest.raises(PermissionError, match='Input|Hidden'):
            read({'path': path})
    with pytest.raises(PermissionError, match='PSE_READ_DIR'):
        build_default_registry((), tmp_path).get('read_text_file').handler({'path': 'sample.txt'})


def test_process_does_not_inherit_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv('AZURE_OPENAI_API_KEY', 'synthetic-secret')
    run = build_default_registry((sys.executable,), tmp_path).get('run_process').handler
    result = run({'executable': sys.executable, 'arguments': [
        '-c', 'import os; print(os.getenv("AZURE_OPENAI_API_KEY", "absent"))',
    ]})
    assert isinstance(result, ToolExecutionResult)
    assert result.success and result.stdout.strip() == 'absent'


def test_process_allowlist(tmp_path: Path) -> None:
    registry = build_default_registry(("python",), tmp_path)
    with pytest.raises(PermissionError):
        registry.get("run_process").handler({
            "executable": "bash", "arguments": ["-c", "echo unsafe"]
        })
