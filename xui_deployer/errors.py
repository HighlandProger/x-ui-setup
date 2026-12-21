from __future__ import annotations

from .models import CommandResult


class DeploymentError(Exception):
    pass


class SshCommandError(DeploymentError):
    def __init__(self, message: str, result: CommandResult):
        super().__init__(message)
        self.result = result


class SshTransportError(DeploymentError):
    pass


class PanelApiError(DeploymentError):
    pass
