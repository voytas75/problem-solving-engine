from __future__ import annotations

import logging
import math
import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import find_dotenv

from .config import Settings
from .execution_guard import executor_lock_held


def _database(path: Path) -> tuple[str, str]:
    path = path.resolve()
    if not path.exists():
        return 'WARN', 'Database absent; initialize it through normal startup.'
    if not path.is_file():
        return 'FAIL', 'Database path is not a regular file; check PSE_DB_PATH.'
    if any(Path(f'{path}{suffix}').exists() for suffix in ('-wal', '-shm', '-journal')):
        return 'SKIP', 'SQLite sidecar present; recheck with the service stopped cleanly.'
    # Immutable inspection avoids creating SQLite sidecars. This is not a write probe.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as con:
        for table, columns in {
            'tasks': {'task_id', 'status', 'created_at', 'updated_at', 'payload'},
            'approvals': {'approval_id', 'task_id', 'prompt', 'status', 'created_at',
                          'decision_by', 'decision_reason', 'decided_at'},
        }.items():
            actual = {row[1] for row in con.execute(f'PRAGMA table_info({table})')}
            if not columns <= actual:
                return 'FAIL', 'SQLite schema mismatch; check the database and project version.'
    return 'OK', 'Expected SQLite tables and columns found; write readiness not tested.'


def _provider(settings: Settings, model: str) -> tuple[str, str]:
    route, _, deployment = model.partition('/')
    if route not in {'azure', 'azure_ai'} or not deployment.strip():
        return 'FAIL', 'Configure an Azure deployment route (azure/ or azure_ai/).'
    if settings.llm_auth_mode not in {'api_key', 'entra'}:
        return 'FAIL', 'Set PSE_LLM_AUTH_MODE to api_key or entra.'
    azure = route == 'azure'
    endpoint = settings.azure_openai_endpoint if azure else settings.azure_ai_endpoint
    key = settings.azure_openai_api_key if azure else settings.azure_ai_api_key
    prefix = 'AZURE_OPENAI' if azure else 'AZURE_AI'
    parsed = urlsplit(endpoint)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or any(c.isspace() for c in endpoint)):
        return 'FAIL', f'Set {prefix}_ENDPOINT to an HTTPS URL without user credentials.'
    if parsed.port == 0:
        return 'FAIL', f'Check the port in {prefix}_ENDPOINT.'
    if settings.llm_auth_mode == 'api_key' and not key.strip():
        return 'FAIL', f'Configure {prefix}_API_KEY.'
    if azure and not settings.azure_openai_api_version.strip():
        return 'FAIL', 'Configure AZURE_OPENAI_API_VERSION.'
    return 'OK', 'Required local provider settings present; credentials not verified.'


def _import_sdk(module: str) -> bool:
    env = {name: os.environ[name] for name in ('SYSTEMROOT', 'WINDIR') if name in os.environ}
    env['LITELLM_LOCAL_MODEL_COST_MAP'] = 'True'
    env['LITELLM_TELEMETRY'] = 'False'
    result = subprocess.run(
        [sys.executable, '-IB', '-c', f'import {module}'], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False,
    )
    return result.returncode == 0


def run_doctor(mode: str) -> int:
    failed = False

    def report(name: str, status: str, message: str) -> None:
        nonlocal failed
        failed |= status == 'FAIL'
        print(f'{status:4} {name}: {message}')

    supported = sys.version_info >= (3, 13)
    report('python', 'OK' if supported else 'FAIL', 'Python 3.13+ required.')
    try:
        imported = _import_sdk('litellm')
    except (OSError, subprocess.TimeoutExpired):
        imported = False
    report('litellm', 'OK' if imported else 'FAIL',
           'SDK imports.' if imported else 'Import failed; reinstall project dependencies.')
    try:
        disabled = os.getenv('PYTHON_DOTENV_DISABLED', '').lower() in {'1','true','t','yes','y'}
        path = '' if disabled else find_dotenv()
        if disabled:
            report('dotenv', 'SKIP', '.env loading disabled; checking environment only.')
        elif not path:
            report('dotenv', 'SKIP', 'No .env found; checking effective environment.')
        elif os.name != 'posix':
            report('dotenv', 'SKIP', 'POSIX permission check unavailable.')
        elif stat.S_IMODE(Path(path).stat().st_mode) & 0o077:
            report('dotenv', 'WARN', 'Restrict .env permissions to the owner (chmod 600).')
        else:
            report('dotenv', 'OK', '.env has no group or other permission bits.')
        dotenv_logger = logging.getLogger('dotenv.main')
        was_disabled = dotenv_logger.disabled
        dotenv_logger.disabled = True
        try:
            settings = Settings.from_env()
        finally:
            dotenv_logger.disabled = was_disabled
    except (OSError, RuntimeError, ValueError):
        report('configuration', 'FAIL', 'Cannot load settings; check .env and numeric parameters.')
    else:
        if not math.isfinite(settings.timeout_seconds) or settings.timeout_seconds <= 0:
            report('timeout', 'FAIL', 'Set LLM_TIMEOUT_SECONDS to a positive finite number.')
        for name, model in [('primary', settings.model), ('escalation', settings.escalation_model)]:
            if name == 'escalation' and not model:
                report(name, 'SKIP', 'Optional deployment not configured.')
                continue
            try:
                report(name, *_provider(settings, model))
            except ValueError:
                report(name, 'FAIL', 'Malformed provider endpoint; fix the URL.')
        if settings.llm_auth_mode == 'entra':
            try:
                imported = _import_sdk('azure.identity')
            except (OSError, subprocess.TimeoutExpired):
                imported = False
            report('entra', 'OK' if imported else 'FAIL',
                   'SDK imports.' if imported else 'Install the azure-entra extra.')
        if mode == 'api':
            present = bool(settings.agent_api_token.strip())
            report('api token', 'OK' if present else 'FAIL',
                   'Token configured.' if present else 'Set PSE_AGENT_API_TOKEN.')
            if not 1 <= settings.api_port <= 65535:
                report('api port', 'FAIL', 'Set PSE_API_PORT within 1–65535.')
        try:
            report('sqlite', *_database(settings.database_path))
        except (OSError, sqlite3.Error, ValueError):
            report('sqlite', 'FAIL', 'Read failed; check SQLite integrity and file access.')
        if sys.platform != 'linux':
            report('executor lock', 'SKIP', 'Execution coordination requires local Linux storage.')
        else:
            try:
                held = executor_lock_held(settings.database_path)
            except (OSError, RuntimeError, ValueError):
                report('executor lock', 'FAIL', 'Cannot inspect lock; check path and access.')
            else:
                if held:
                    report('executor lock', 'WARN', 'Executor active; second start blocked.')
                else:
                    report('executor lock', 'OK', 'No active executor lock detected at check time.')
    report('Azure connectivity', 'SKIP', 'Offline diagnostics do not contact Azure.')
    return int(failed)
