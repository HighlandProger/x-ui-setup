from __future__ import annotations

from .ssh_client import SshClient


class UfwManager:
    def __init__(self, ssh: SshClient) -> None:
        self._ssh = ssh

    def is_active(self) -> bool:
        result = self._ssh.run_as_root(
            "command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null || true",
            timeout=30,
            check=False,
        )
        return "Status: active" in result.stdout

    def allow_port(self, port: int, protocol: str = "tcp") -> None:
        self._ssh.run_as_root(f"ufw allow {int(port)}/{protocol}", timeout=60)
