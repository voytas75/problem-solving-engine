from pathlib import Path

import pytest

from problem_solving_engine.tools import build_default_registry


def test_read_text_file_and_path_traversal(tmp_path: Path) -> None:
    (tmp_path / "sample.txt").write_text("hello", encoding="utf-8")
    registry = build_default_registry(("python",), tmp_path)
    assert registry.get("read_text_file").handler({"path": "sample.txt"}) == "hello"
    with pytest.raises(ValueError):
        registry.get("read_text_file").handler({"path": "../secret.txt"})


def test_process_allowlist(tmp_path: Path) -> None:
    registry = build_default_registry(("python",), tmp_path)
    with pytest.raises(PermissionError):
        registry.get("run_process").handler({
            "executable": "bash", "arguments": ["-c", "echo unsafe"]
        })
