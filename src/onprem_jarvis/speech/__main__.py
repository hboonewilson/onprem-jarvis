"""Run the speech service: `python -m onprem_jarvis.speech`.

The only place collaborators are constructed. Everything else receives them.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

import uvicorn
from fastapi import FastAPI

from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.core.observability import configure, get_logger, log_fields
from onprem_jarvis.speech.api import create_app
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine import (
    QwenEngine,
    ResidentEngine,
    SerializedSpeechEngine,
    WhisperEngine,
    WorkerSupervisor,
)
from onprem_jarvis.speech.engine.worker_process import subprocess_launcher
from onprem_jarvis.speech.exceptions import EngineFailedError
from onprem_jarvis.speech.gpu_lock import GpuLock
from onprem_jarvis.speech.readiness import Check, ReadinessProbe, readiness_checks
from onprem_jarvis.speech.runner import SubprocessScriptRunner
from onprem_jarvis.speech_worker.protocol import Op

logger = get_logger(__name__)

SERVICE_NAME = "onprem_jarvis.speech"


def build_app(config: SpeechConfig) -> FastAPI:
    """Wire the configured engine into the app.

    `resident` (the default) serves from one warm worker, loaded in the
    background once the app is served; `/ready` waits for it. `cold` runs a
    reference script per request behind the GPU lock.

    Args:
        config: Validated service settings.

    Returns:
        The application, not yet serving.
    """
    if config.engine == "resident":
        worker = WorkerSupervisor(
            subprocess_launcher(config.python, config.voice_models_dir),
            start_timeout_s=config.worker_start_timeout_s,
            timeouts={
                Op.TRANSCRIBE: config.transcribe_timeout_s,
                Op.SYNTHESIZE: config.synthesize_timeout_s,
            },
            queue_wait_s=config.gpu_wait_s,
        )
        engine = ResidentEngine(worker, config.work_dir)
        checks: dict[str, Check] = {**readiness_checks(config), "worker": engine.ready}
        return create_app(
            config, engine, ReadinessProbe(checks), on_startup=lambda: start_worker(engine)
        )
    return _build_cold_app(config)


def start_worker(engine: ResidentEngine) -> None:
    """Load the worker now. A failure is logged; the next request retries."""
    try:
        engine.start()
    except EngineFailedError as error:
        logger.error("speech.worker.start_failed", extra=log_fields(reason=str(error)))


def _build_cold_app(config: SpeechConfig) -> FastAPI:
    runner = SubprocessScriptRunner(config.voice_models_dir, config.python)
    engine = SerializedSpeechEngine(
        WhisperEngine(runner, config.work_dir, config.transcribe_timeout_s),
        QwenEngine(runner, config.work_dir, config.synthesize_timeout_s),
        GpuLock(config.gpu_lock_path, config.gpu_wait_s),
    )
    return create_app(config, engine, ReadinessProbe(readiness_checks(config)))


def main(
    env: Mapping[str, str] = os.environ,
    serve: Callable[..., Any] = uvicorn.run,
) -> None:
    """Configure observability, parse config and serve until stopped.

    Args:
        env: Environment to read settings from.
        serve: `uvicorn.run`, injectable for tests.

    Raises:
        ConfigError: If the environment is invalid. Logged first.
    """
    configure(SERVICE_NAME, level=env.get("LOG_LEVEL", "INFO"))
    try:
        config = SpeechConfig.from_env(env)
    except ConfigError as error:
        logger.error("speech.config.invalid", extra=log_fields(reason=str(error)))
        raise
    logger.info(
        "speech.service.starting",
        extra=log_fields(
            host=config.host,
            port=config.port,
            voice_models_dir=str(config.voice_models_dir),
            gpu_lock_path=str(config.gpu_lock_path),
            engine=config.engine,
            authenticated=config.api_token is not None,
        ),
    )
    if config.api_token is None:
        logger.warning(
            "speech.auth.disabled",
            extra=log_fields(open_paths="all"),
        )
    serve(build_app(config), host=config.host, port=config.port)


if __name__ == "__main__":  # pragma: no cover
    main()
