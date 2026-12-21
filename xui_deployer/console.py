from __future__ import annotations

from .models import DeploymentResult


def info(message: str) -> None:
    print(f"[*] {message}", flush=True)


def success(message: str) -> None:
    print(f"[+] {message}", flush=True)


def error(message: str) -> None:
    print(f"[-] {message}", flush=True)


def print_result(result: DeploymentResult) -> None:
    print()
    print("=== Результат развёртывания ===")
    print(f"Статус установки панели: {'Установлен' if result.panel_installed else 'Пропущен'}")
    print(f"Адрес панели: {result.panel_url}")
    print(f"Доступ к панели: {result.username}:{result.password}")
    print("Inbound:")
    for inbound in result.inbounds:
        status = "создан" if inbound.created else "уже существует"
        print(f"  - {inbound.name}: порт {inbound.port} ({status})")
