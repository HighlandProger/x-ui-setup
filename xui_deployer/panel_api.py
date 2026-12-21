from __future__ import annotations

import time
from typing import Any

import requests
import urllib3

from .errors import PanelApiError

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class PanelApiClient:
    def __init__(
        self,
        host: str,
        port: int,
        base_path: str,
        username: str,
        password: str,
        retries: int = 3,
        retry_delay: float = 2.0,
    ) -> None:
        self._base_url = f"https://{host}:{port}{base_path}"
        self._username = username
        self._password = password
        self._retries = retries
        self._retry_delay = retry_delay
        self._timeout = (10, 30)
        self._csrf_token = ""
        self._session = requests.Session()
        self._session.verify = False
        self._session.trust_env = False
        self._session.headers.update(
            {
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
            }
        )

    def login(self) -> None:
        csrf_token = self._fetch_csrf_token()
        response = self._request(
            "POST",
            "login",
            data={"username": self._username, "password": self._password},
            headers={"X-CSRF-Token": csrf_token},
        )
        payload = self._parse_json(response)
        if not payload.get("success"):
            raise PanelApiError(f"Не удалось авторизоваться в панели: {payload.get('msg', 'неизвестная ошибка')}")
        self._csrf_token = self._fetch_csrf_token()

    def list_inbounds(self) -> list[dict[str, Any]]:
        response = self._request("GET", "panel/api/inbounds/list")
        payload = self._parse_json(response)
        if not payload.get("success"):
            raise PanelApiError(f"Не удалось получить список inbound: {payload.get('msg', 'неизвестная ошибка')}")
        obj = payload.get("obj")
        return obj if isinstance(obj, list) else []

    def get_new_x25519_cert(self) -> dict[str, str]:
        response = self._request("GET", "panel/api/server/getNewX25519Cert")
        payload = self._parse_json(response)
        if not payload.get("success"):
            raise PanelApiError(f"Не удалось получить ключи Reality: {payload.get('msg', 'неизвестная ошибка')}")
        obj = payload.get("obj")
        if not isinstance(obj, dict) or not obj.get("privateKey") or not obj.get("publicKey"):
            raise PanelApiError("Панель вернула неполные ключи Reality")
        return {"privateKey": str(obj["privateKey"]), "publicKey": str(obj["publicKey"])}

    def add_inbound(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        response = self._request(
            "POST",
            "panel/api/inbounds/add",
            json=payload,
            headers={"X-CSRF-Token": self._csrf_token},
        )
        data = self._parse_json(response)
        if not data.get("success"):
            raise PanelApiError(f"Не удалось создать inbound {payload.get('remark')}: {data.get('msg', 'неизвестная ошибка')}")
        obj = data.get("obj")
        return obj if isinstance(obj, dict) else None

    def _fetch_csrf_token(self) -> str:
        response = self._request("GET", "csrf-token")
        payload = self._parse_json(response)
        token = payload.get("obj")
        if not payload.get("success") or not isinstance(token, str) or not token:
            raise PanelApiError("Не удалось получить CSRF-токен панели")
        self._csrf_token = token
        return token

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = f"{self._base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(1, self._retries + 1):
            try:
                response = self._session.request(method, url, timeout=self._timeout, **kwargs)
                if response.status_code >= 500:
                    last_error = PanelApiError(f"HTTP {response.status_code}")
                else:
                    return response
            except requests.RequestException as exc:
                last_error = exc
            if attempt < self._retries:
                time.sleep(self._retry_delay)
        raise PanelApiError(f"Ошибка запроса к панели {method} {path}: {last_error}")

    @staticmethod
    def _parse_json(response: requests.Response) -> dict[str, Any]:
        if response.status_code >= 400:
            raise PanelApiError(f"Панель вернула HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise PanelApiError("Панель вернула некорректный JSON") from exc
        if not isinstance(data, dict):
            raise PanelApiError("Панель вернула неожиданный формат ответа")
        return data
