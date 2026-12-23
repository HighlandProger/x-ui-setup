from __future__ import annotations

from . import console
from .errors import DeploymentError, PanelApiError
from .geo import GeoLocator
from .inbound_manager import InboundManager
from .models import DeploymentResult
from .panel_api import PanelApiClient
from .panel_manager import PanelManager
from .port_allocator import PortAllocator
from .ssh_client import SshClient
from .ufw import UfwManager


class Deployer:
    def __init__(self, host: str, ssh_username: str, ssh_password: str) -> None:
        self._host = host
        self._ssh_username = ssh_username
        self._ssh_password = ssh_password

    def run(self) -> DeploymentResult:
        console.info(f"Подключение по SSH к {self._host}...")
        ssh = SshClient(self._host, self._ssh_username, self._ssh_password)
        ssh.connect()
        console.success("SSH-соединение установлено")
        try:
            return self._deploy(ssh)
        finally:
            ssh.close()

    def _deploy(self, ssh: SshClient) -> DeploymentResult:
        country = GeoLocator().lookup(self._host)
        console.info(f"Страна сервера: {country.flag} {country.name}")
        allocator = PortAllocator(ssh)
        panel = PanelManager(ssh, allocator)
        already_installed = panel.is_installed()
        if already_installed:
            console.info("Панель 3X-UI уже установлена — установка пропущена")
        else:
            console.info("Панель 3X-UI не найдена — запуск установки")
            panel.install(self._host)
            console.success("Панель 3X-UI установлена")

        info = panel.read_settings()
        console.info(f"Настройки панели: порт {info.port}, basePath {info.base_path}")

        ufw = UfwManager(ssh)
        ufw_active = ufw.is_active()
        if ufw_active:
            console.info("UFW активен — открываю порт панели")
            ufw.allow_port(info.port)

        https_changed = panel.ensure_https(info, self._host)
        if https_changed:
            console.info("Настроен бездоменный самоподписанный сертификат панели")
        if https_changed or info.port not in allocator.used_ports():
            console.info("Перезапуск панели...")
            panel.restart()
        allocator.wait_until_listening(info.port)

        api = PanelApiClient(
            self._host,
            info.port,
            info.base_path,
            PanelManager.PANEL_USERNAME,
            PanelManager.PANEL_PASSWORD,
        )
        self._login(api, panel, allocator, info.port)
        console.success("Авторизация в API панели выполнена")

        manager = InboundManager(
            api,
            allocator,
            ufw if ufw_active else None,
            info.port,
            country,
            info.cert_file,
            info.key_file,
        )
        inbounds = manager.ensure_all()

        return DeploymentResult(
            panel_installed=not already_installed,
            panel_url=f"https://{self._host}:{info.port}{info.base_path}",
            username=PanelManager.PANEL_USERNAME,
            password=PanelManager.PANEL_PASSWORD,
            inbounds=inbounds,
        )

    @staticmethod
    def _login(
        api: PanelApiClient,
        panel: PanelManager,
        allocator: PortAllocator,
        port: int,
    ) -> None:
        try:
            api.login()
            return
        except PanelApiError:
            console.info("Не удалось войти с admin:admin123 — сброс учётных данных панели")
        panel.reset_credentials()
        panel.restart()
        allocator.wait_until_listening(port)
        try:
            api.login()
        except PanelApiError as exc:
            raise DeploymentError(f"Не удалось авторизоваться в панели после сброса пароля: {exc}") from exc
