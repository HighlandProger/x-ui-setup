from __future__ import annotations

import re
import secrets
import shlex
import string

from . import console
from .errors import DeploymentError, SshCommandError
from .models import CommandResult, PanelInfo
from .port_allocator import PortAllocator
from .ssh_client import SshClient


def generate_base_path() -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(16))


class PanelManager:
    XUI_BIN = "/usr/local/x-ui/x-ui"
    INSTALL_URL = "https://raw.githubusercontent.com/mhsanaei/3x-ui/master/install.sh"
    PANEL_USERNAME = "admin"
    PANEL_PASSWORD = "admin123"
    SELF_SIGNED_DIR = "/root/cert/selfsigned"
    SELF_SIGNED_CERT = f"{SELF_SIGNED_DIR}/fullchain.pem"
    SELF_SIGNED_KEY = f"{SELF_SIGNED_DIR}/privkey.pem"

    def __init__(self, ssh: SshClient, allocator: PortAllocator) -> None:
        self._ssh = ssh
        self._allocator = allocator

    def is_installed(self) -> bool:
        result = self._ssh.run(f"test -x {shlex.quote(self.XUI_BIN)}", check=False)
        return result.exit_code == 0

    def install(self, host: str) -> None:
        port = self._allocator.allocate(set())
        base_path = generate_base_path()
        console.info(f"Порт панели: {port}, basePath: /{base_path}/")
        self._ensure_curl()
        env = {
            "XUI_NONINTERACTIVE": "1",
            "XUI_DB_TYPE": "sqlite",
            "XUI_SSL_MODE": "none",
            "XUI_PANEL_PORT": str(port),
            "XUI_WEB_BASE_PATH": base_path,
            "XUI_USERNAME": self.PANEL_USERNAME,
            "XUI_PASSWORD": self.PANEL_PASSWORD,
            "XUI_SERVER_IP": host,
        }
        env_prefix = " ".join(f"{key}={shlex.quote(value)}" for key, value in env.items())
        installer = f"curl -fsSL {shlex.quote(self.INSTALL_URL)} | bash"
        command = f"env {env_prefix} bash -c {shlex.quote(installer)}"
        console.info("Установка панели 3X-UI (может занять несколько минут)...")
        try:
            self._ssh.run_as_root(command, timeout=900, sensitive=True)
        except SshCommandError as exc:
            self._raise_install_error(exc.result)
        if not self.is_installed():
            raise DeploymentError("Установка 3X-UI завершилась, но бинарный файл панели не найден")

    def read_settings(self) -> PanelInfo:
        result = self._ssh.run_as_root(f"{shlex.quote(self.XUI_BIN)} setting -show", timeout=60)
        output = result.stdout
        port_match = re.search(r"^port:\s*(\d+)\s*$", output, re.MULTILINE)
        path_match = re.search(r"^webBasePath:\s*(.*?)\s*$", output, re.MULTILINE)
        if not port_match:
            raise DeploymentError("Не удалось определить порт панели из настроек x-ui")
        base_path = self._normalize_base_path(path_match.group(1) if path_match else "/")
        cert_result = self._ssh.run_as_root(
            f"{shlex.quote(self.XUI_BIN)} setting -getCert", timeout=60
        )
        cert_file, key_file = self._parse_cert_settings(cert_result.stdout)
        return PanelInfo(
            port=int(port_match.group(1)),
            base_path=base_path,
            cert_file=cert_file,
            key_file=key_file,
        )

    def ensure_https(self, info: PanelInfo, host: str) -> bool:
        if self._cert_files_usable(info):
            return False
        cert_path, key_path = self._generate_self_signed(host)
        info.cert_file = cert_path
        info.key_file = key_path
        self._ssh.run_as_root(
            f"{shlex.quote(self.XUI_BIN)} cert "
            f"-webCert {shlex.quote(cert_path)} "
            f"-webCertKey {shlex.quote(key_path)}",
            timeout=60,
        )
        return True

    def reset_credentials(self) -> None:
        command = (
            f"{shlex.quote(self.XUI_BIN)} setting "
            f"-username {shlex.quote(self.PANEL_USERNAME)} "
            f"-password {shlex.quote(self.PANEL_PASSWORD)} "
            "-resetTwoFactor"
        )
        self._ssh.run_as_root(command, timeout=60, sensitive=True)

    def restart(self) -> None:
        self._ssh.run_as_root("systemctl restart x-ui", timeout=90)

    def _ensure_curl(self) -> None:
        command = (
            "command -v curl >/dev/null 2>&1 || "
            "(apt-get update -qq && apt-get install -y -qq curl ca-certificates)"
        )
        self._ssh.run_as_root(command, timeout=300)

    def _cert_files_usable(self, info: PanelInfo) -> bool:
        if not info.cert_file or not info.key_file:
            return False
        command = (
            f"test -s {shlex.quote(info.cert_file)} && "
            f"test -s {shlex.quote(info.key_file)}"
        )
        result = self._ssh.run_as_root(command, timeout=30, check=False)
        return result.exit_code == 0

    def _generate_self_signed(self, host: str) -> tuple[str, str]:
        cert_path = self.SELF_SIGNED_CERT
        key_path = self.SELF_SIGNED_KEY
        prepare = (
            f"mkdir -p {shlex.quote(self.SELF_SIGNED_DIR)} && "
            f"chmod 700 {shlex.quote(self.SELF_SIGNED_DIR)} && "
            f"openssl ecparam -name prime256v1 -genkey -noout -out {shlex.quote(key_path)}"
        )
        subject = shlex.quote(f"/CN={host}")
        alt_name = shlex.quote(f"subjectAltName=IP:{host}")
        command = (
            f"{prepare} && openssl req -x509 -new -key {shlex.quote(key_path)} "
            f"-out {shlex.quote(cert_path)} -days 3650 -subj {subject} -addext {alt_name}"
        )
        result = self._ssh.run_as_root(command, timeout=60, check=False)
        if result.exit_code != 0:
            fallback = (
                f"{prepare} && openssl req -x509 -new -key {shlex.quote(key_path)} "
                f"-out {shlex.quote(cert_path)} -days 3650 -subj {subject}"
            )
            self._ssh.run_as_root(fallback, timeout=60)
        self._ssh.run_as_root(
            f"chmod 600 {shlex.quote(key_path)} && chmod 644 {shlex.quote(cert_path)}",
            timeout=30,
        )
        return cert_path, key_path

    @staticmethod
    def _normalize_base_path(value: str) -> str:
        value = value.strip()
        if not value or value == "/":
            return "/"
        if not value.startswith("/"):
            value = "/" + value
        if not value.endswith("/"):
            value += "/"
        return value

    @staticmethod
    def _parse_cert_settings(output: str) -> tuple[str, str]:
        cert_match = re.search(r"^cert:\s*(.*?)\s*$", output, re.MULTILINE)
        key_match = re.search(r"^key:\s*(.*?)\s*$", output, re.MULTILINE)
        cert_file = cert_match.group(1).strip() if cert_match else ""
        key_file = key_match.group(1).strip() if key_match else ""
        return cert_file, key_file

    def _raise_install_error(self, result: CommandResult) -> None:
        output = result.stdout.strip()
        tail = output[-1500:]
        tail = tail.replace(self.PANEL_PASSWORD, "***")
        message = f"Ошибка установки 3X-UI (код {result.exit_code})"
        if tail:
            message += f": {tail}"
        raise DeploymentError(message)
