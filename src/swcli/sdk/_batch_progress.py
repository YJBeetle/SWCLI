"""Local-only batch step boundaries. No callbacks run inside a daemon operation."""
from __future__ import annotations

from dataclasses import dataclass, replace
from inspect import iscoroutinefunction
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from .client import BatchReceipt


class BatchCancelled(Exception):
    """The next step was skipped at the caller's request."""


class BatchCallbackError(Exception):
    """An observer failed. The original exception is available as __cause__."""


@dataclass(frozen=True)
class BatchProgress:
    """One finished step, indexed from 1. Unknown native flags stay None."""
    step: int
    total: int
    operation: str
    request_id: str
    status: str
    may_have_changed: Optional[bool]
    api_saved: Optional[bool]

    def to_dict(self) -> dict[str, object]:
        """Return JSON-compatible metadata, without arguments or native payloads."""
        return dict(step=self.step, total=self.total, operation=self.operation, request_id=self.request_id,
                    status=self.status, may_have_changed=self.may_have_changed, api_saved=self.api_saved)


Progress = Callable[[BatchProgress], None]
Cancelled = Callable[[], bool]


def validate_hooks(progress: Optional[Progress], cancelled: Optional[Cancelled]) -> None:
    for hook in (progress, cancelled):
        if hook is not None and (not callable(hook) or iscoroutinefunction(hook)
                                 or iscoroutinefunction(getattr(hook, "__call__", None))):
            raise TypeError("batch progress and cancelled hooks must be synchronous callables")


def stop_reason(previous: Optional[BatchReceipt], cancelled: Optional[Cancelled]) -> Optional[Exception]:
    if previous is not None and previous.progress_error is not None:
        return previous.progress_error
    if cancelled is not None:
        try:
            stop = cancelled()
            if type(stop) is not bool:
                raise TypeError("cancelled must return a bool")
        except Exception as exc:
            error = BatchCallbackError("batch cancellation check failed before dispatch")
            error.__cause__ = exc
            return error
        if stop:
            return BatchCancelled("batch cancelled before dispatch")
    return None


def report(receipt: BatchReceipt, step: int, total: int, progress: Optional[Progress]) -> BatchReceipt:
    if progress is None:
        return receipt
    changed = saved = None
    if receipt.response is not None and receipt.error is None:
        result = receipt.response.result
        if isinstance(result, dict):
            mutation = result.get("mutation")
            if isinstance(mutation, dict) and type(mutation.get("may_have_changed")) is bool:
                changed = bool(mutation["may_have_changed"])
            if receipt.operation in ("document.save", "document.save-as") and type(result.get("api_saved")) is bool:
                saved = bool(result["api_saved"])
    if receipt.status == "outcome_unknown":
        changed = True
    try:
        progress(BatchProgress(step, total, receipt.operation, receipt.request_id, receipt.status, changed, saved))
    except Exception as exc:
        error = BatchCallbackError("batch progress callback failed after dispatch")
        error.__cause__ = exc
        return replace(receipt, progress_error=error)
    return receipt
