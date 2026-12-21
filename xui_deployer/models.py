from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    stdout: str


@dataclass
class PanelInfo:
    port: int
    base_path: str
    cert_file: str = ""
    key_file: str = ""


@dataclass
class InboundResult:
    name: str
    port: int
    created: bool


@dataclass
class DeploymentResult:
    panel_installed: bool
    panel_url: str
    username: str
    password: str
    inbounds: list[InboundResult] = field(default_factory=list)
