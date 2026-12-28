"""The optional log file sink: a JSON log that outlives its container.

A containerized service's stdout goes to the Docker `json-file` driver, which
keeps it under `/var/lib/docker/containers/<id>/`. That file is **deleted
when the container is recreated**, and the driver rotates by size only, so it
can express neither durability nor a retention period in days. On 2026-11-29
an image rebuild erased 13 days of real phone turns this way
(`docs/plans/completed/plan-durable-bridge-log.md`).

So `LOG_FILE` may name a second destination for the same JSON lines, on a
bind-mounted host directory. Nothing here rotates: the file is written
through `logging.handlers.WatchedFileHandler`, which reopens the path when
the inode under it changes, so **`logrotate` on the host owns rotation** and
retention. The snippet there says `nocreate`, so this handler also makes the
replacement file, which is how it comes out owned by the service rather than
by root. `deploy/logging/RUNBOOK.md` has the snippet and why.

The variable is parsed into `LogFileSettings` at the boundary; nothing deeper
reads it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from logging.handlers import WatchedFileHandler
from pathlib import Path
from typing import Final

from onprem_jarvis.core.exceptions import ConfigError

#: Absolute path of the durable JSON log. Unset or blank turns the sink off,
#: which is what Compose renders when no host directory is named.
LOG_FILE_VARIABLE: Final = "LOG_FILE"
#: Written by one process only, and read by whoever debugs it.
_FILE_ENCODING: Final = "utf-8"


@dataclass(frozen=True)
class LogFileSettings:
    """Where a service writes its durable JSON log.

    Attributes:
        path: Absolute path of the log file. Its directory exists and is
            expected to be a bind mount from the host, so the file survives
            the container.
    """

    path: Path


def log_file_settings(env: Mapping[str, str]) -> LogFileSettings | None:
    """Read `LOG_FILE` into typed settings, or `None` when the sink is off.

    Args:
        env: Variable names to values, e.g. `os.environ`.

    Returns:
        The validated settings, or `None` when `LOG_FILE` is unset or blank.

    Raises:
        ConfigError: The path is relative, names a directory, or sits in a
            directory that does not exist. Each of those would otherwise show
            up as a log that is quietly missing when it is next needed.
    """
    raw = env.get(LOG_FILE_VARIABLE, "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        raise ConfigError(
            f"{LOG_FILE_VARIABLE}={raw} is not an absolute path. A relative one resolves "
            "against the service's working directory, which is inside the container and dies "
            "with it. Name a path under the bind-mounted log directory."
        )
    if path.is_dir():
        raise ConfigError(
            f"{LOG_FILE_VARIABLE}={raw} is a directory. Name the file itself, "
            f"e.g. {raw.rstrip('/')}/bridge.log."
        )
    if not path.parent.is_dir():
        raise ConfigError(
            f"{LOG_FILE_VARIABLE}={raw} is in {path.parent}, which does not exist. That "
            "directory must be bind-mounted from the host and writable by this service's "
            "user; see deploy/logging/RUNBOOK.md."
        )
    return LogFileSettings(path=path)


def build_file_handler(settings: LogFileSettings, formatter: logging.Formatter) -> logging.Handler:
    """Build the durable file handler, formatted exactly like the stream.

    Args:
        settings: Where the log file goes.
        formatter: The same formatter the stream handler uses, so the durable
            record and `docker logs` cannot drift apart.

    Returns:
        A `WatchedFileHandler`, which reopens the path when `logrotate`
        replaces the file under it.

    Raises:
        OSError: The file cannot be opened, e.g. the directory is not
            writable by this service's user.
    """
    handler = WatchedFileHandler(settings.path, encoding=_FILE_ENCODING)
    handler.setFormatter(formatter)
    return handler
