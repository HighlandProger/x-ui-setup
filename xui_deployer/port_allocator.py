from __future__ import annotations

import secrets
import time

from .errors import DeploymentError
from .ssh_client import SshClient


class PortAllocator:
    RANGE_START = 20000
    RANGE_END = 50000

    def __init__(self, ssh: SshClient) -> None:
        self._ssh = ssh

    def allocate(self, reserved: set[int]) -> int:
        while True:
            used = self.used_ports() | reserved
            for _ in range(50):
                candidate = secrets.randbelow(self.RANGE_END - self.RANGE_START + 1) + self.RANGE_START
                if candidate not in used:
                    return candidate
            time.sleep(1)

    def used_ports(self) -> set[int]:
        result = self._ssh.run(
            "ss -H -ltn 2>/dev/null || netstat -ltn 2>/dev/null",
            check=False,
        )
        ports: set[int] = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            local_address = parts[3]
            port_text = local_address.rsplit(":", 1)[-1]
            if port_text.isdigit():
                ports.add(int(port_text))
        return ports

    def wait_until_listening(self, port: int, timeout: float = 30) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if port in self.used_ports():
                return
            time.sleep(1)
        raise DeploymentError(f"Панель не начала прослушивать порт {port} за {timeout:.0f} с")
