from __future__ import annotations

import getpass
import sys

from xui_deployer import console
from xui_deployer.deployer import Deployer
from xui_deployer.errors import DeploymentError


def read_server_input() -> tuple[str, str, str]:
    host = input("IP сервера: ").strip()
    if not host:
        raise DeploymentError("IP сервера не указан")
    username = input("SSH логин [root]: ").strip() or "root"
    password = getpass.getpass("SSH пароль: ")
    if not password:
        raise DeploymentError("SSH пароль не указан")
    return host, username, password


def main() -> int:
    try:
        host, username, password = read_server_input()
        result = Deployer(host, username, password).run()
    except DeploymentError as exc:
        console.error(str(exc))
        return 1
    except KeyboardInterrupt:
        console.error("Выполнение прервано")
        return 130
    console.print_result(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
