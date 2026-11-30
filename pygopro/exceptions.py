"""Exceptions raised by pygopro."""

from __future__ import annotations


class GoProError(Exception):
    """Base error."""


class GoProConnectionError(GoProError):
    """The camera could not be reached (asleep, off, other network)."""


class GoProAuthError(GoProError):
    """COHN credentials or certificate were rejected."""


class GoProControllerUnavailableError(GoProError):
    """HTTP 503 "Unable to establish comminucation with settings controller".

    The web server is up but cannot open its POSIX message queue to gpControlD.
    Observed on the MAX2 (H24.02.01.34.00) after a ``wired_usb`` request: the state
    survives the power button (which only suspends the camera) and is cleared only
    by removing the battery.
    """


class GoProCommandError(GoProError):
    """The camera answered with an error for a specific command."""

    def __init__(self, message: str, status: int | None = None, body: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class GoProBleError(GoProError):
    """A BLE operation failed (not paired, encryption missing, timeout)."""
