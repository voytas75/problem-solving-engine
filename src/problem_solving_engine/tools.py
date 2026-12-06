from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    handler: Callable[[dict[str, Any]], str]
    requires_approval: bool = True


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise KeyError(f"Tool is not registered: {name}")
        return self._tools[name]

    def descriptions(self) -> list[dict[str, str]]:
        return [
            {"name": t.name, "description": t.description}
            for t in self._tools.values()
        ]


def build_default_registry(
    allowed_executables: tuple[str, ...], working_directory: Path
) -> ToolRegistry:
    registry = ToolRegistry()

    def read_text_file(args: dict[str, Any]) -> str:
        relative = Path(str(args["path"]))
        target = (working_directory / relative).resolve()
        if working_directory not in target.parents and target != working_directory:
            raise ValueError("Path traversal is not allowed.")
        if not target.is_file():
            raise FileNotFoundError(target)
        if target.stat().st_size > 2_000_000:
            raise ValueError("File exceeds 2 MB limit.")
        return target.read_text(encoding="utf-8", errors="replace")

    def run_process(args: dict[str, Any]) -> str:
        executable = str(args["executable"])
        arguments = args.get("arguments", [])
        if executable not in allowed_executables:
            raise PermissionError(f"Executable is not allow-listed: {executable}")
        if not isinstance(arguments, list) or not all(
            isinstance(item, str) for item in arguments
        ):
            raise ValueError("arguments must be a list of strings.")
        if len(arguments) > 40:
            raise ValueError("Too many process arguments.")
        completed = subprocess.run(
            [executable, *arguments],
            cwd=working_directory,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            shell=False,
        )
        output = (completed.stdout + "\n" + completed.stderr).strip()
        return f"exit_code={completed.returncode}\n{output[:20000]}"

    registry.register(ToolSpec(
        name="read_text_file",
        description="Read a UTF-8 text file under the configured working directory. "
                    "Arguments: {path: relative_path}. Read-only.",
        handler=read_text_file,
        requires_approval=False,
    ))
    registry.register(ToolSpec(
        name="run_process",
        description="Run an allow-listed executable without a shell. "
                    "Arguments: {executable: string, arguments: string[]}. "
                    "Treat as potentially mutating; requires approval.",
        handler=run_process,
        requires_approval=True,
    ))
    return registry
