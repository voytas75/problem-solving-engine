from __future__ import annotations

import argparse
import sys

from .config import Settings
from .engine import ProblemSolvingEngine
from .llm import LiteLLMClient
from .models import TaskInput
from .store import TaskStore
from .typed_tools import build_runtime_registry


def _approval(_task_id: str, prompt: str) -> bool:
    print("\nOPERATION APPROVAL REQUIRED")
    print(prompt)
    answer = input("Proceed? Type exactly 'yes': ").strip()
    return answer == "yes"


def main() -> None:
    parser = argparse.ArgumentParser(prog="ps-engine")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Run a problem-solving task")
    run_parser.add_argument("problem")
    run_parser.add_argument("--objective", default="")
    run_parser.add_argument("--environment", default="unspecified")
    run_parser.add_argument("--criterion", action="append", default=[])

    sub.add_parser("list", help="List stored tasks")
    show_parser = sub.add_parser("show", help="Show a stored task")
    show_parser.add_argument("task_id")
    doctor_parser = sub.add_parser("doctor", help="Check local readiness without running tasks")
    doctor_parser.add_argument("--mode", choices=("cli", "api"), default="cli")

    args = parser.parse_args()
    if args.command == "doctor":
        from .doctor import run_doctor

        raise SystemExit(run_doctor(args.mode))
    settings = Settings.from_env()
    if args.command == "run":
        if settings.tool_profile == "user-systemd-test":
            parser.error("The user-systemd-test profile requires the REST API and split tokens.")
        from .execution_guard import execution_guard

        with execution_guard(settings.database_path) as path:
            _run(args, settings, TaskStore(path))
        return

    if not settings.database_path.is_file():
        if args.command == "list":
            return
        print("Task not found.", file=sys.stderr)
        raise SystemExit(1)
    store = TaskStore(settings.database_path, read_only=True)

    if args.command == "list":
        for item in store.list():
            print(f"{item['task_id']}  {item['status']}  {item['created_at']}")
        return

    if args.command == "show":
        task = store.get(args.task_id)
        if not task:
            print("Task not found.", file=sys.stderr)
            raise SystemExit(1)
        print(task.model_dump_json(indent=2))
        return

def _run(args: argparse.Namespace, settings: Settings, store: TaskStore) -> None:
    llm = LiteLLMClient(settings)
    try:
        engine = ProblemSolvingEngine(
            settings=settings,
            llm=llm,
            store=store,
            tools=build_runtime_registry(settings),
            approval_callback=_approval,
        )
        task_input = TaskInput(
            problem=args.problem,
            objective=args.objective,
            environment=args.environment,
            success_criteria=args.criterion,
        )
        task = engine.run(task_input)
        print(f"\nTask ID: {task.task_id}")
        print(f"Status: {task.status.value}")
        print(task.final_report)
        if task.status.value not in {"COMPLETED"}:
            raise SystemExit(2)
    finally:
        llm.close()


if __name__ == "__main__":
    main()
