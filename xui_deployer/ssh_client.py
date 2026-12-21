from __future__ import annotations

import select
import shlex
import time

import paramiko

from .errors import DeploymentError, SshCommandError, SshTransportError
from .models import CommandResult


class SshClient:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        retries: int = 3,
        retry_delay: float = 2.0,
    ) -> None:
        self._host = host
        self._username = username
        self._password = password
        self._retries = retries
        self._retry_delay = retry_delay
        self._client: paramiko.SSHClient | None = None

    def connect(self) -> None:
        last_error: Exception | None = None
        for attempt in range(1, self._retries + 1):
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                client.connect(
                    hostname=self._host,
                    port=22,
                    username=self._username,
                    password=self._password,
                    timeout=15,
                    banner_timeout=30,
                    auth_timeout=20,
                    look_for_keys=False,
                    allow_agent=False,
                )
                self._client = client
                return
            except paramiko.AuthenticationException as exc:
                client.close()
                raise DeploymentError("Ошибка аутентификации по SSH") from exc
            except (paramiko.SSHException, OSError) as exc:
                client.close()
                last_error = exc
                if attempt < self._retries:
                    time.sleep(self._retry_delay)
        raise DeploymentError(f"Не удалось подключиться по SSH: {last_error}")

    def run(
        self,
        command: str,
        timeout: float = 120,
        check: bool = True,
        sudo: bool = False,
        sensitive: bool = False,
    ) -> CommandResult:
        full_command, stdin_data = self._prepare_command(command, sudo)
        last_error: SshTransportError | None = None
        for attempt in range(1, self._retries + 1):
            try:
                if not self._is_connected():
                    self.close()
                    self.connect()
                result = self._exec(full_command, timeout, stdin_data)
                if check and result.exit_code != 0:
                    self._raise_command_error(command, result, sensitive)
                return result
            except SshTransportError as exc:
                last_error = exc
                if attempt < self._retries:
                    time.sleep(self._retry_delay)
        raise DeploymentError(f"Ошибка SSH-соединения при выполнении команды: {last_error}")

    def run_as_root(self, command: str, **kwargs) -> CommandResult:
        return self.run(command, sudo=True, **kwargs)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _is_connected(self) -> bool:
        if self._client is None:
            return False
        transport = self._client.get_transport()
        return transport is not None and transport.is_active()

    def _prepare_command(self, command: str, sudo: bool) -> tuple[str, bytes | None]:
        if not sudo or self._username == "root":
            return command, None
        wrapped = f"sudo -S -p '' sh -c {shlex.quote(command)}"
        return wrapped, (self._password + "\n").encode()

    def _exec(self, command: str, timeout: float, stdin_data: bytes | None) -> CommandResult:
        assert self._client is not None
        transport = self._client.get_transport()
        if transport is None or not transport.is_active():
            raise SshTransportError("SSH-соединение не активно")
        channel = None
        try:
            channel = transport.open_session()
            channel.settimeout(timeout)
            channel.set_combine_stderr(True)
            channel.exec_command(command)
            if stdin_data:
                channel.sendall(stdin_data)
            output = b""
            deadline = time.monotonic() + timeout
            while True:
                while channel.recv_ready():
                    output += channel.recv(65536)
                if channel.exit_status_ready() and not channel.recv_ready():
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DeploymentError(f"SSH-команда превысила таймаут {timeout:.0f} с")
                select.select([channel], [], [], min(remaining, 0.2))
            exit_code = channel.recv_exit_status()
            return CommandResult(exit_code=exit_code, stdout=output.decode("utf-8", "replace"))
        except DeploymentError:
            raise
        except (paramiko.SSHException, OSError, EOFError) as exc:
            raise SshTransportError(str(exc)) from exc
        finally:
            if channel is not None:
                try:
                    channel.close()
                except Exception:
                    pass

    @staticmethod
    def _raise_command_error(command: str, result: CommandResult, sensitive: bool) -> None:
        if sensitive:
            raise SshCommandError(
                f"Команда завершилась с кодом {result.exit_code}", result
            )
        output = result.stdout.strip()
        tail = f": {output[-500:]}" if output else ""
        visible_command = command if len(command) <= 200 else command[:200] + "..."
        raise SshCommandError(
            f"Команда '{visible_command}' завершилась с кодом {result.exit_code}{tail}",
            result,
        )
