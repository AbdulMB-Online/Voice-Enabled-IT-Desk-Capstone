"""Keeps what a caller says out of the logs.

Pipecat logs every transcript and every sentence it speaks, through loguru and past our redactor.
The websocket library logs whole messages at debug level.
"""

import logging

from loguru import logger

_LIBRARIES = ("aiohttp", "aioice", "aiortc", "azure", "deepgram", "websockets")


def quiet_libraries() -> None:
    """Loguru is used by Pipecat alone, so it may write nowhere at all."""
    logger.remove()
    for name in _LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
