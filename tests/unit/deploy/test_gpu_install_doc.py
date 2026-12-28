"""The GPU speech install document may not drift from what the code requires.

A stranger with a CUDA box builds `~/voice_models/` by hand from this one
document (`deploy/speech/GPU-INSTALL.md`). Three things in it are not prose:
the four scripts the resident worker imports at runtime, the two checkpoint
directory names the frozen scripts hardcode, and the settings the service
reads. Each is written down somewhere else in the tree as well, so each can
rot. These tests tie the document to those sources.

The license duty is checked here too. `guide-gpu-speech-licenses.md` says the
repository ships none of the three downloads, and that our whole obligation is
to name each source where the reader will meet it -- which is this document.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest

#: Where a reader finds the install, named for the component it installs.
_INSTALL_DOC: Final = Path("deploy") / "speech" / "GPU-INSTALL.md"
#: The frozen scripts and their hashes; the source of truth for what to copy.
_SHA256SUMS: Final = Path("reference") / "voice_models" / "SHA256SUMS"
#: Where the four scripts live in this repository.
_REFERENCE_DIR: Final = Path("reference") / "voice_models"
#: Every setting, with its default and an explanation: the speech service's
#: own file, and the root template where the bridge's `SPEECH_CLIENT*` live.
_ENV_EXAMPLES: Final = (Path("deploy") / "speech" / "speech.env.example", Path(".env.example"))
#: Where the three downloads and their licenses are recorded.
_LICENSE_GUIDE: Final = Path("docs") / "onprem-jarvis" / "guide-gpu-speech-licenses.md"

#: A `sha256sum` line: the hash, two spaces, the file name.
_SUMS_LINE: Final = re.compile(r"^[0-9a-f]{64}\s+(?P<name>\S+)$", re.MULTILINE)
#: A checkpoint directory a frozen script resolves under its own `models/`.
_MODEL_DIR: Final = re.compile(r"""MODEL\s*=\s*ROOT\s*/\s*"models"\s*/\s*"(?P<name>[^"]+)\"""")
#: A setting of this service, wherever it is named: `SPEECH_*` or `TTS_*`.
_SETTING: Final = re.compile(r"\b(?:SPEECH|TTS)_[A-Z0-9_]+\b")
#: How `speech.env.example` defines one, live (`KEY=`) or commented out.
_DEFINITION: Final = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.MULTILINE)
#: One row of the license guide's table: the backticked source, then the
#: license it carries, e.g. `qwen-tts` ... Apache-2.0.
_SOURCE_ROW: Final = re.compile(
    r"^\|[^|]+\|\s*`(?P<source>[^`]+)`[^|]*\|\s*(?P<license>[^|\s]+)\s*\|", re.MULTILINE
)


@pytest.fixture(scope="session")
def install_doc(repo_root: Path) -> str:
    """The GPU speech install document exactly as written."""
    return (repo_root / _INSTALL_DOC).read_text(encoding="utf-8")


def test_install_doc_tells_the_reader_to_copy_every_frozen_script(
    repo_root: Path, install_doc: str
) -> None:
    sums = (repo_root / _SHA256SUMS).read_text(encoding="utf-8")
    scripts = [match["name"] for match in _SUMS_LINE.finditer(sums)]
    assert scripts, f"{_SHA256SUMS} lists no scripts"

    missing = sorted(name for name in scripts if name not in install_doc)

    assert not missing, (
        f"{_INSTALL_DOC} never names {', '.join(missing)}. The resident worker imports "
        f"three of the four at runtime, so a reader who copies fewer cannot start it."
    )


def test_install_doc_names_the_checkpoint_directories_the_scripts_require(
    repo_root: Path, install_doc: str
) -> None:
    required = sorted(
        {
            match["name"]
            for script in sorted((repo_root / _REFERENCE_DIR).glob("*.py"))
            for match in _MODEL_DIR.finditer(script.read_text(encoding="utf-8"))
        }
    )
    assert required, f"No MODEL directory found in {_REFERENCE_DIR}; has the pattern changed?"

    missing = [name for name in required if name not in install_doc]

    assert not missing, (
        f"{_INSTALL_DOC} does not name the checkpoint directory {', '.join(missing)}. "
        f"The frozen scripts resolve `models/<that exact name>` and exit if it is absent, "
        f"so the download step has to use the same spelling."
    )


def test_install_doc_names_every_download_and_its_license(
    repo_root: Path, install_doc: str
) -> None:
    guide = (repo_root / _LICENSE_GUIDE).read_text(encoding="utf-8")
    rows = [(match["source"], match["license"]) for match in _SOURCE_ROW.finditer(guide)]
    assert len(rows) == 3, f"Expected three downloads in {_LICENSE_GUIDE}, found {rows}"

    missing = sorted(
        f"{source} ({license_})"
        for source, license_ in rows
        if source not in install_doc or license_ not in install_doc
    )

    assert not missing, (
        f"{_INSTALL_DOC} does not name {', '.join(missing)}. We redistribute none of the "
        f"three downloads, and naming each source and its license where the reader "
        f"downloads it is the whole of our license duty ({_LICENSE_GUIDE})."
    )


def test_install_doc_names_no_setting_the_service_does_not_have(
    repo_root: Path, install_doc: str
) -> None:
    documented: set[str] = set()
    for example in _ENV_EXAMPLES:
        documented |= set(_DEFINITION.findall((repo_root / example).read_text(encoding="utf-8")))

    unknown = sorted(set(_SETTING.findall(install_doc)) - documented)

    names = " or ".join(str(example) for example in _ENV_EXAMPLES)
    assert not unknown, (
        f"{_INSTALL_DOC} names {', '.join(unknown)}, which {names} does not define. A "
        f"renamed setting leaves prose behind that still reads as instructions."
    )
