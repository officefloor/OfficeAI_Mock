"""Starts the mock's AI interface and its control port."""

from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from .app import create_app
from .control import create_control_app
from .settings import Settings
from .state import MockState

LOGGER = logging.getLogger(__name__)

AI_PORT = 8080
CONTROL_PORT = 8090


def main() -> None:
    level = os.environ.get("OFFICEAI_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = Settings.from_environment()
    state = MockState(settings)
    asyncio.run(serve(create_app(state), create_control_app(state)))


async def serve(app, control) -> None:
    """Serves the AI interface and the control port together."""

    ai_config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=AI_PORT,
        log_level="info",
        log_config=None,
        access_log=True,
    )
    control_config = uvicorn.Config(
        control,
        host="0.0.0.0",
        port=CONTROL_PORT,
        log_level="info",
        log_config=None,
        access_log=True,
    )
    ai_server = uvicorn.Server(ai_config)
    control_server = uvicorn.Server(control_config)
    ai_server.install_signal_handlers = False
    control_server.install_signal_handlers = False
    await asyncio.gather(ai_server.serve(), control_server.serve())


if __name__ == "__main__":
    main()
