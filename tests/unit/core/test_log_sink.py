"""Behavior of the optional log file sink: parsing, validation, the handler.

The file is the bridge's only record that outlives its container
(`docs/plans/completed/plan-durable-bridge-log.md`), so a misconfigured path has
to be a loud startup failure rather than a silently missing log.
"""

from __future__ import annotations

import json
import logging
from logging.handlers import WatchedFileHandler
from pathlib import Path

import pytest

from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.core.log_sink import (
    LOG_FILE_VARIABLE,
    LogFileSettings,
    build_file_handler,
    log_file_settings,
)
from onprem_jarvis.core.observability import JsonFormatter


def test_log_file_settings_unset_variable_returns_none() -> None:
    assert log_file_settings({}) is None


@pytest.mark.parametrize("value", ["", "   ", "\t"])
def test_log_file_settings_blank_value_returns_none(value: str) -> None:
    # Compose renders `${BRIDGE_LOG_DIR:+...}` as an empty string when the
    # host directory is unset, so blank must mean off, not malformed.
    assert log_file_settings({LOG_FILE_VARIABLE: value}) is None


def test_log_file_settings_absolute_path_in_an_existing_directory_is_accepted(
    tmp_path: Path,
) -> None:
    target = tmp_path / "bridge.log"

    assert log_file_settings({LOG_FILE_VARIABLE: str(target)}) == LogFileSettings(path=target)


def test_log_file_settings_surrounding_whitespace_is_ignored(tmp_path: Path) -> None:
    target = tmp_path / "bridge.log"

    settings = log_file_settings({LOG_FILE_VARIABLE: f"  {target}  "})

    assert settings == LogFileSettings(path=target)


def test_log_file_settings_relative_path_raises_config_error() -> None:
    # A relative path resolves against the container's working directory,
    # which is inside the container and therefore dies with it.
    with pytest.raises(ConfigError, match=LOG_FILE_VARIABLE):
        log_file_settings({LOG_FILE_VARIABLE: "logs/bridge.log"})


def test_log_file_settings_missing_directory_raises_config_error(tmp_path: Path) -> None:
    # The directory is a bind mount. A missing one means the mount is absent,
    # which must be said at startup, not discovered as a lost log later.
    missing = tmp_path / "absent" / "bridge.log"

    with pytest.raises(ConfigError, match="bind-mounted"):
        log_file_settings({LOG_FILE_VARIABLE: str(missing)})


def test_log_file_settings_directory_as_the_path_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="is a directory"):
        log_file_settings({LOG_FILE_VARIABLE: str(tmp_path)})


def test_build_file_handler_watches_the_inode_so_logrotate_can_rename(tmp_path: Path) -> None:
    """logrotate owns rotation; the handler must notice the file it replaces."""
    handler = build_file_handler(LogFileSettings(path=tmp_path / "bridge.log"), JsonFormatter())
    try:
        assert isinstance(handler, WatchedFileHandler)
    finally:
        handler.close()


def test_build_file_handler_writes_one_json_object_per_record(tmp_path: Path) -> None:
    target = tmp_path / "bridge.log"
    handler = build_file_handler(LogFileSettings(path=target), JsonFormatter())
    record = logging.LogRecord(
        name="onprem_jarvis.bridge.turn",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="turn.started",
        args=None,
        exc_info=None,
    )
    record.turn_id = "t-1"

    handler.handle(record)
    handler.close()

    (line,) = target.read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["event"] == "turn.started"
    assert json.loads(line)["turn_id"] == "t-1"


def test_build_file_handler_reopens_the_path_after_a_rotation(tmp_path: Path) -> None:
    """A renamed file is what `logrotate ... create` leaves behind."""
    target = tmp_path / "bridge.log"
    handler = build_file_handler(LogFileSettings(path=target), JsonFormatter())

    def emit(event: str) -> None:
        handler.handle(
            logging.LogRecord(
                name="onprem_jarvis.bridge",
                level=logging.INFO,
                pathname=__file__,
                lineno=1,
                msg=event,
                args=None,
                exc_info=None,
            )
        )

    emit("before.rotation")
    target.rename(tmp_path / "bridge.log-20261130")
    emit("after.rotation")
    handler.close()

    assert "after.rotation" in target.read_text(encoding="utf-8")
    assert "before.rotation" not in target.read_text(encoding="utf-8")
