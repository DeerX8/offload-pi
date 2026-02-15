\
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional, List

import yaml
from pydantic import BaseModel, Field


HostMode = Literal["tailscale", "lan", "auto"]


class AuthConfig(BaseModel):
    enabled: bool = False
    username: str = "admin"
    # PBKDF2 hash of password (hex)
    password_hash: str = ""
    # random salt (hex)
    salt: str = ""


class SMBConfig(BaseModel):
    lan_host: str = ""
    tailscale_host: str = ""
    host_mode: HostMode = "tailscale"

    share: str = ""
    username: str = ""
    password: str = ""  # stored plaintext in config; credentials file is created with 0600 perms
    domain: str = ""
    smb_version: str = "3.0"
    mount_point: str = "/mnt/offload_smb"


class StorageConfig(BaseModel):
    smb: SMBConfig = Field(default_factory=SMBConfig)
    destination_default_subdir: str = "offload"


class SourceConfig(BaseModel):
    preferred_root: str = ""  # auto-detect if empty


class DiscordConfig(BaseModel):
    enabled: bool = False
    webhook_url: str = ""
    notify_thresholds: List[int] = Field(default_factory=lambda: [25, 50, 75, 100])


class NotificationsConfig(BaseModel):
    discord: DiscordConfig = Field(default_factory=DiscordConfig)


class AppConfig(BaseModel):
    title: str = "Offload Pi"
    host: str = "0.0.0.0"
    port: int = 8080
    auth: AuthConfig = Field(default_factory=AuthConfig)


class Config(BaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    source: SourceConfig = Field(default_factory=SourceConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)


def load_config(path: str) -> Config:
    p = Path(path)
    if not p.exists():
        cfg = Config()
        save_config(path, cfg)
        return cfg

    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return Config.model_validate(data)


def save_config(path: str, cfg: Config) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg.model_dump(), f, sort_keys=False, allow_unicode=True)
    os.replace(tmp, p)
