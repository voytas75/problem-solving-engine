"""Offline, opt-in typed tool pilot."""

import re
from collections.abc import Callable
from ipaddress import ip_address
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .tools import PreparedTool, ToolRegistry, ToolSpec


class DnsRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    name: str = Field(min_length=1, max_length=253)
    record_type: Literal['A', 'AAAA']


class DnsResult(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    addresses: tuple[str, ...] = Field(min_length=1, max_length=16)


class TypedToolError(ValueError):
    """A stable, safe-to-report diagnostic category."""


ID = 'dns.resolve_fixture.v1'


def build_fixture_registry(
    transport: Callable[[DnsRequest, float], tuple[str, ...]],
    *, capabilities: frozenset[str],
) -> ToolRegistry:
    def prepare(raw: dict[str, object]) -> PreparedTool:
        try:
            request = DnsRequest.model_validate(raw)
        except ValidationError:
            raise TypedToolError('INVALID_ARGUMENTS') from None
        if not request.name.isascii() or not all(
            re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', label)
            for label in request.name.split('.')
        ):
            raise TypedToolError('INVALID_ARGUMENTS')
        request = request.model_copy(update={'name': request.name.lower()})
        if request.name != 'health.example.test' or 'fixture.dns.read' not in capabilities:
            raise TypedToolError('SCOPE_DENIED')

        def execute() -> str:
            deadline = monotonic() + 1
            try:
                addresses = transport(request, deadline)
            except TimeoutError:
                raise TypedToolError('TIMEOUT') from None
            except Exception:
                raise TypedToolError('TRANSPORT_ERROR') from None
            if monotonic() >= deadline:
                raise TypedToolError('TIMEOUT')
            if isinstance(addresses, tuple) and len(addresses) > 16:
                raise TypedToolError('LIMIT_EXCEEDED')
            if addresses == ():
                raise TypedToolError('NOT_FOUND')
            try:
                result = DnsResult(addresses=addresses)
                if any(len(value) > 45 for value in result.addresses):
                    raise TypedToolError('LIMIT_EXCEEDED')
                expected = '192.0.2.1' if request.record_type == 'A' else '2001:db8::1'
                if tuple(map(ip_address, result.addresses)) != (ip_address(expected),):
                    raise TypedToolError('INVALID_RESULT')
            except TypedToolError:
                raise
            except ValueError:
                raise TypedToolError('INVALID_RESULT') from None
            output = result.model_dump_json()
            if len(output.encode()) > 4096:
                raise TypedToolError('LIMIT_EXCEEDED')
            return output

        return PreparedTool(request.model_dump_json(), execute)

    def reject_direct(_raw: dict[str, object]) -> str:
        raise TypedToolError('PREPARATION_REQUIRED')

    registry = ToolRegistry()
    registry.register(ToolSpec(ID, 'Offline fixture only. Arguments: {name, record_type: A|AAAA}.',
                               reject_direct, requires_approval=True, prepare=prepare))
    return registry
