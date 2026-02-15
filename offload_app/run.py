\
from __future__ import annotations

import os

import uvicorn

from .config import load_config


def main() -> None:
    config_path = os.environ.get("OFFLOAD_CONFIG", "/etc/offload/config.yaml")
    cfg = load_config(config_path)
    uvicorn.run(
        "offload_app.main:app",
        host=cfg.app.host,
        port=int(cfg.app.port),
        log_level="info",
    )


if __name__ == "__main__":
    main()
