from __future__ import annotations

import argparse
import json
import os
import sys

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ps-agent", description="Agent client for Problem Solving Engine"
    )
    parser.add_argument("--url", default=os.getenv("PSE_AGENT_API_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--token", default=os.getenv("PSE_AGENT_API_TOKEN", ""))
    sub = parser.add_subparsers(dest="command", required=True)
    submit = sub.add_parser("submit")
    submit.add_argument("problem")
    submit.add_argument("--objective", default="")
    submit.add_argument("--environment", default="unspecified")
    submit.add_argument("--agent", default="hermes")
    status = sub.add_parser("status")
    status.add_argument("task_id")
    sub.add_parser("approvals")
    decide = sub.add_parser("decide")
    decide.add_argument("approval_id")
    decide.add_argument("--approve", action="store_true")
    decide.add_argument("--by", required=True)
    decide.add_argument("--reason", default="")
    args = parser.parse_args()

    if not args.token:
        parser.error("Set PSE_AGENT_API_TOKEN or pass --token.")
    headers = {"Authorization": f"Bearer {args.token}"}
    try:
        with httpx.Client(base_url=args.url.rstrip("/"), headers=headers, timeout=30) as client:
            if args.command == "submit":
                response = client.post("/v1/tasks", json={"source_agent": args.agent, "task": {
                    "problem": args.problem, "objective": args.objective,
                    "environment": args.environment,
                }})
            elif args.command == "status":
                response = client.get(f"/v1/tasks/{args.task_id}")
            elif args.command == "approvals":
                response = client.get("/v1/approvals")
            else:
                response = client.post(f"/v1/approvals/{args.approval_id}/decision", json={
                    "approved": args.approve, "decided_by": args.by, "reason": args.reason,
                })
            response.raise_for_status()
            print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    except httpx.HTTPError as exc:
        print(f"Agent API error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
