from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from problem_solving_engine.api import create_app
from problem_solving_engine.config import Settings
from problem_solving_engine.store import TaskStore


def test_split_tokens(tmp_path):
    cfg = replace(make_settings(tmp_path), approver_api_token='operator-fixture')
    agent = {'Authorization': 'Bearer test-secret'}
    operator = {'Authorization': 'Bearer operator-fixture'}
    path = '/v1/approvals/fixture/decision'
    body = {'approved': True, 'decided_by': 'fixture'}
    with TestClient(create_app(cfg)) as client:
        store = TaskStore(cfg.database_path)
        store.create_approval('fixture', 'task', 'fixture')
        assert client.get('/health').status_code == 200
        assert client.get('/v1/approvals').status_code == 401
        assert client.get('/v1/tasks', headers=agent).status_code == 200
        assert client.post('/v1/tasks', headers=operator, json={}).status_code == 403
        assert client.get('/v1/approvals', headers=agent).status_code == 403
        assert client.post(path, headers=agent, json=body).status_code == 403
        assert len(store.list_approvals('PENDING')) == 1
        assert client.get('/v1/approvals', headers=operator).status_code == 200
        assert client.post(path, headers=operator, json=body).status_code == 200
        assert client.post(path, headers=operator, json=body).status_code == 409


def test_equal_tokens_fail_before_database_creation(tmp_path):
    cfg = make_settings(tmp_path)
    with pytest.raises(RuntimeError, match='tokens must differ'):
        create_app(replace(cfg, approver_api_token=cfg.agent_api_token))
    assert not list(tmp_path.iterdir())


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        azure_openai_endpoint="https://example.openai.azure.com",
        azure_openai_api_key="not-used", azure_openai_api_version="2025-04-01-preview",
        azure_ai_endpoint="", azure_ai_api_key="", llm_auth_mode="api_key",
        model="azure/test-deployment",
        escalation_model="", timeout_seconds=5, database_path=tmp_path / "engine.db",
        max_iterations=2, require_approval=True, allowed_executables=("python",),
        working_directory=tmp_path, agent_api_token="test-secret",
        approval_timeout_seconds=30, api_host="127.0.0.1", api_port=8765,
    )


def test_api_requires_bearer_token(tmp_path: Path) -> None:
    client = TestClient(create_app(make_settings(tmp_path)))
    assert client.get("/health").status_code == 200
    assert client.get("/v1/tasks").status_code == 401
    response = client.get("/v1/tasks", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200


def test_submit_returns_task_id_and_persists_receipt(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path))
    service = app.state.service
    original_submit = service.submit
    service.submit = lambda task_input, task_id, source_agent="unspecified": service.store.save(
        __import__("problem_solving_engine.models", fromlist=["TaskRecord"]).TaskRecord(
            task_id=task_id, task_input=task_input, source_agent=source_agent
        )
    )
    client = TestClient(app)
    response = client.post("/v1/tasks", headers={"Authorization": "Bearer test-secret"}, json={
        "source_agent": "hermes",
        "task": {"problem": "Check DNS resolution", "objective": "Confirm resolver works"},
    })
    assert response.status_code == 202
    task_id = response.json()["task_id"]
    stored = service.store.get(task_id)
    assert stored is not None
    assert stored.source_agent == "hermes"
    service.submit = original_submit
