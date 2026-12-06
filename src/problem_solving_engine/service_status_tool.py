"""Read-only service-status contract; transports must be injected explicitly."""

from collections.abc import Callable
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .tools import PreparedTool, ToolRegistry, ToolSpec
from .typed_tools import TypedToolError

SERVICE_STATUS_ID = 'service.status.local.v1'
SERVICE_STATUS_CAPABILITY = 'service.status.read'


class ServiceStatusRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    alias: Literal['test-service']


class ServiceObservation(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    unit: Literal['pse-test.service']
    state: Literal['active', 'inactive', 'failed']


def build_service_status_registry(
    read: Callable[[str, float], ServiceObservation],
    verify: Callable[[str, float], ServiceObservation],
    *,
    capabilities: frozenset[str],
) -> ToolRegistry:
    if read is verify:
        raise ValueError('Service status requires distinct read and verification adapters.')

    def prepare(raw: dict[str, object]) -> PreparedTool:
        try:
            request = ServiceStatusRequest.model_validate(raw)
        except ValidationError:
            raise TypedToolError('INVALID_ARGUMENTS') from None
        if SERVICE_STATUS_CAPABILITY not in capabilities:
            raise TypedToolError('SCOPE_DENIED')
        unit = 'pse-test.service'

        def execute() -> str:
            deadline = monotonic() + 5

            def observe(adapter: Callable[[str, float], ServiceObservation]) -> ServiceObservation:
                if monotonic() >= deadline:
                    raise TypedToolError('TIMEOUT')
                try:
                    observation = adapter(unit, deadline)
                except TypedToolError:
                    raise
                except TimeoutError:
                    raise TypedToolError('TIMEOUT') from None
                except Exception:
                    raise TypedToolError('OBSERVATION_FAILED') from None
                if monotonic() >= deadline:
                    raise TypedToolError('TIMEOUT')
                if type(observation) is not ServiceObservation:
                    raise TypedToolError('INVALID_RESULT')
                # Validate again: model_construct can bypass adapter-side validation.
                try:
                    return ServiceObservation.model_validate(observation.model_dump())
                except ValidationError:
                    raise TypedToolError('INVALID_RESULT') from None

            observed = observe(read)
            if observed != observe(verify):
                raise TypedToolError('UNVERIFIED_RESULT')
            return observed.model_dump_json()

        return PreparedTool(
            f'{request.alias} → {unit}; local read only; deadline: 5 s',
            execute,
            'Separate verifier agreed on unit and state.',
            (('alias', request.alias), ('unit', unit)),
        )

    def reject_direct(_raw: dict[str, object]) -> str:
        raise TypedToolError('PREPARATION_REQUIRED')

    registry = ToolRegistry()
    registry.register(ToolSpec(
        SERVICE_STATUS_ID, 'Read the test service state. Arguments: {alias: test-service}.',
        reject_direct, requires_approval=True, prepare=prepare,
    ))
    return registry
