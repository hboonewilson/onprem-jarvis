"""The bridge's log must outlive its container, and expire after 90 days.

On 2026-11-29 a `docker compose up -d --build` erased 13 days of real phone
turns, because the `json-file` driver keeps the log under the container it
belongs to (`docs/plans/completed/plan-durable-bridge-log.md`). These tests hold
the two halves of the fix in place: the bind mount that puts the log on the
host, and the `logrotate` snippet that prunes it by time.

As in `test_compose_profiles.py`, reading the repository's own deployment
files is the point.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest

from deploy.mini_yaml import Yaml

#: Where the log lives inside the container, and the name of the file.
CONTAINER_LOG_DIR: Final = "/var/log/onprem-jarvis"
LOG_FILE_NAME: Final = "bridge.log"
#: The host directory an operator names; unset leaves the sink off.
HOST_DIR_VARIABLE: Final = "BRIDGE_LOG_DIR"
#: Retention, in rotated files, with one rotation per day.
RETAINED_DAYS: Final = 90
#: Directives the snippet must carry, each for a stated reason.
REQUIRED_DIRECTIVES: Final = (
    # 90 days by time needs a rotation per day; the driver rotates by size.
    "daily",
    f"rotate {RETAINED_DAYS}",
    "compress",
    # The bridge notices the rename on its next record, so for a moment it is
    # still appending to the rotated file.
    "delaycompress",
    # The sink is optional: a host that has not turned it on has no file.
    "missingok",
    "notifempty",
    # The bridge recreates its own file, so it owns it. logrotate cannot:
    # 3.22 rejects `create 0640 10001 999` with "unknown user '10001'",
    # because the container's uid is not a user on the host.
    "nocreate",
)


@pytest.fixture(scope="session")
def logrotate_path(repo_root: Path) -> Path:
    """The snippet an operator copies into `/etc/logrotate.d/`."""
    return repo_root / "deploy" / "logging" / "onprem-jarvis-bridge.logrotate"


@pytest.fixture(scope="session")
def logrotate_text(logrotate_path: Path) -> str:
    """The snippet exactly as shipped."""
    return logrotate_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def logrotate_directives(logrotate_text: str) -> str:
    """The snippet with its comments removed, so prose cannot satisfy a check."""
    return "\n".join(
        line for line in logrotate_text.splitlines() if not line.lstrip().startswith("#")
    )


def test_bridge_mounts_the_host_log_directory_read_write(
    services: dict[str, dict[str, Yaml]],
) -> None:
    declared = services["bridge"].get("volumes", [])
    assert isinstance(declared, list)
    mounts = [str(mount) for mount in declared]
    matching = [mount for mount in mounts if mount.endswith(f":{CONTAINER_LOG_DIR}")]

    assert len(matching) == 1, f"exactly one mount must land on {CONTAINER_LOG_DIR}: {mounts}"
    assert HOST_DIR_VARIABLE in matching[0], "the host side must be the operator's directory"
    assert not matching[0].endswith(":ro"), "the bridge writes its log, so this cannot be read-only"


def test_bridge_log_file_sits_inside_the_mounted_directory(
    services: dict[str, dict[str, Yaml]],
) -> None:
    # A path outside the mount would be written inside the container's own
    # filesystem, which is exactly the loss this change exists to stop.
    environment = services["bridge"]["environment"]
    assert isinstance(environment, dict)

    assert f"{CONTAINER_LOG_DIR}/{LOG_FILE_NAME}" in str(environment["LOG_FILE"])


def test_bridge_log_file_is_empty_when_the_host_directory_is_unset(
    services: dict[str, dict[str, Yaml]],
) -> None:
    # Docker creates a missing bind source owned by root, which the bridge's
    # own uid cannot write. So `LOG_FILE` must use the alternate-value form:
    # set the directory and the sink turns on, leave it unset and it stays off.
    environment = services["bridge"]["environment"]
    assert isinstance(environment, dict)

    assert str(environment["LOG_FILE"]).startswith(f"${{{HOST_DIR_VARIABLE}:+")


def test_logrotate_snippet_rotates_the_same_file_the_bridge_writes(
    logrotate_directives: str,
) -> None:
    paths = re.findall(r"^(\S*/\S+)\s*\{", logrotate_directives, re.MULTILINE)

    assert paths, f"the snippet names no log file: {logrotate_directives!r}"
    for path in paths:
        assert Path(path).name in {LOG_FILE_NAME, "*.log"}, path
    assert CONTAINER_LOG_DIR in paths[0], "the snippet must name the documented log directory"


def test_logrotate_snippet_keeps_ninety_days_and_compresses(logrotate_directives: str) -> None:
    missing = [
        directive for directive in REQUIRED_DIRECTIVES if directive not in logrotate_directives
    ]

    assert not missing, f"the snippet is missing {missing}"


def test_logrotate_snippet_leaves_the_new_file_to_the_bridge_itself(
    logrotate_directives: str,
) -> None:
    # A file logrotate creates belongs to root, and the bridge runs as
    # uid 10001, so it could not write to it. logrotate cannot be told that
    # uid either: 3.22 answers `create 0640 10001 999` with "unknown user
    # '10001'", because the container's user is not a user on the host. So
    # the handler recreates the file, as its own user, on its next record.
    assert not re.search(r"^\s*create\b", logrotate_directives, re.MULTILINE)


def test_logrotate_snippet_does_not_use_copytruncate(logrotate_directives: str) -> None:
    # It would lose every line written between the copy and the truncate.
    # The comments may mention it; the directives may not use it.
    assert "copytruncate" not in logrotate_directives
