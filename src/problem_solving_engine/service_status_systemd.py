"""Explicit adapter for the dedicated user-systemd test unit only."""

import subprocess
from time import monotonic

from .service_status_tool import ServiceObservation, build_service_status_registry
from .tools import ToolRegistry
from .typed_tools import TypedToolError

_UNIT = 'pse-test.service'


def _query(unit: str, deadline: float, *options: str) -> subprocess.CompletedProcess[str]:
    if unit != _UNIT:
        raise TypedToolError('SCOPE_DENIED')
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    try:
        return subprocess.run(
            ['/usr/bin/systemctl', '--user', '--no-pager', *options, '--', _UNIT],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=remaining, text=True, check=False,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError from None


def _read(unit: str, deadline: float) -> ServiceObservation:
    result = _query(unit, deadline, 'show', '-p', 'Id,LoadState,ActiveState')
    fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if result.returncode != 0 or fields.get('Id') != unit or fields.get('LoadState') != 'loaded':
        raise TypedToolError('UNIT_NOT_LOADED')
    return ServiceObservation.model_validate({'unit': unit, 'state': fields.get('ActiveState')})


def _verify(unit: str, deadline: float) -> ServiceObservation:
    result = _query(unit, deadline, 'is-active')
    state = result.stdout.strip()
    if (result.returncode, state) not in {(0, 'active'), (3, 'inactive'), (3, 'failed')}:
        raise TypedToolError('UNVERIFIED_RESULT')
    return ServiceObservation.model_validate({'unit': unit, 'state': state})


def build_user_systemd_test_registry(*, capabilities: frozenset[str]) -> ToolRegistry:
    return build_service_status_registry(_read, _verify, capabilities=capabilities)
