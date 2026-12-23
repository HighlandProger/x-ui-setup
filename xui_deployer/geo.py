from __future__ import annotations

import time
from dataclasses import dataclass

import requests

from .errors import DeploymentError


@dataclass(frozen=True)
class Country:
    name: str
    code: str
    flag: str


class GeoLocator:
    def __init__(
        self,
        retries: int = 3,
        retry_delay: float = 2.0,
        timeout: float = 10.0,
    ) -> None:
        self._retries = retries
        self._retry_delay = retry_delay
        self._timeout = timeout
        self._headers = {
            "Accept": "application/json",
            "User-Agent": "x-ui-auto-deployer/1.0",
        }

    def lookup(self, host: str) -> Country:
        providers = (self._lookup_ipwho_is, self._lookup_ipapi_co)
        last_error: Exception | None = None
        for provider in providers:
            try:
                return self._with_retries(lambda: provider(host))
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
        raise DeploymentError(
            f"Не удалось определить страну сервера по IP {host}: {last_error}"
        )

    def _with_retries(self, action) -> Country:
        last_error: Exception | None = None
        for attempt in range(1, self._retries + 1):
            try:
                return action()
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if attempt < self._retries:
                    time.sleep(self._retry_delay)
        assert last_error is not None
        raise last_error

    def _lookup_ipwho_is(self, host: str) -> Country:
        response = requests.get(
            f"https://ipwho.is/{host}",
            headers=self._headers,
            timeout=self._timeout,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("success") is False:
            message = data.get("message", "некорректный ответ") if isinstance(data, dict) else "некорректный ответ"
            raise ValueError(f"ipwho.is: {message}")
        name = data.get("country") or data.get("country_name")
        code = data.get("country_code")
        flag_data = data.get("flag")
        flag = flag_data.get("emoji") if isinstance(flag_data, dict) else ""
        return self._build_country(name, code, flag)

    def _lookup_ipapi_co(self, host: str) -> Country:
        response = requests.get(
            f"https://ipapi.co/{host}/json/",
            headers=self._headers,
            timeout=self._timeout,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            reason = data.get("reason", "некорректный ответ") if isinstance(data, dict) else "некорректный ответ"
            raise ValueError(f"ipapi.co: {reason}")
        return self._build_country(data.get("country_name"), data.get("country_code"), "")

    @staticmethod
    def _build_country(name: object, code: object, emoji: object) -> Country:
        country_name = str(name or "").strip()
        country_code = str(code or "").strip().upper()
        if not country_name or len(country_code) != 2 or not country_code.isalpha():
            raise ValueError("неполные данные о стране")
        flag = str(emoji or "").strip() or GeoLocator._flag_from_code(country_code)
        return Country(name=country_name, code=country_code, flag=flag)

    @staticmethod
    def _flag_from_code(code: str) -> str:
        return "".join(chr(0x1F1E6 + ord(char) - ord("A")) for char in code)
