"""`compose.yaml` is the quickstart's contract; these tests hold it to it.

The promise in `docs/plans/completed/plan-open-source.md` slice 5 is that a
stranger runs `docker compose --profile demo up` and gets a spoken reply with
no GPU, no model download and no API key. Each of those words is an assertion
here, so the promise cannot quietly stop being true.

The structure is read with the loader in `mini_yaml.py`. When Docker is
installed, one test re-reads the same file with `docker compose config` and
insists the two agree, so a loader bug cannot hide a compose bug.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Final

import pytest

from deploy.mini_yaml import Yaml

#: The service every deployment runs. It carries no profile, so `up` with no
#: `--profile` keeps behaving exactly as it did before profiles existed.
BRIDGE: Final = "bridge"
#: Profile name -> the services it adds.
EXPECTED_PROFILES: Final = {
    "demo": {"speech-stub"},
    "local": {"ollama", "speaches"},
    # Somewhere for the spans the bridge already builds (deploy/tracing/RUNBOOK.md).
    "tracing": {"otel-collector", "jaeger"},
}
#: Keys that would put a GPU, or any other host device, in front of a service.
GPU_KEYS: Final = frozenset({"gpus", "runtime", "devices", "deploy"})
#: Variable and environment-key shapes that must never carry a baked-in value.
SECRET_SHAPE: Final = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|CREDENTIAL", re.IGNORECASE)
#: `${NAME}`, `${NAME:-default}` or `${NAME-default}`.
INTERPOLATION: Final = re.compile(
    r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?::?-(?P<default>[^}]*))?\}"
)


def _profiles(body: dict[str, Yaml]) -> set[str]:
    """The profiles a service declares; empty means it always runs."""
    declared = body.get("profiles", [])
    assert isinstance(declared, list), "profiles must be a list"
    return {name for name in declared if isinstance(name, str)}


def _started_by(services: dict[str, dict[str, Yaml]], profile: str) -> set[str]:
    """Service names Compose starts for `--profile <profile>`."""
    return {
        name for name, body in services.items() if not _profiles(body) or profile in _profiles(body)
    }


def test_compose_file_sits_at_the_repository_root(compose_path: Path) -> None:
    # `docker compose --profile demo up` with no `-f` is one less thing for a
    # stranger to get right, and it puts `.env` beside the file that reads it.
    assert compose_path.is_file()


def test_compose_declares_only_the_expected_profiles(
    services: dict[str, dict[str, Yaml]],
) -> None:
    declared: dict[str, set[str]] = {}
    for name, body in services.items():
        for profile in _profiles(body):
            declared.setdefault(profile, set()).add(name)

    assert declared == EXPECTED_PROFILES


def test_bridge_service_declares_no_profile_so_existing_deployments_are_unchanged(
    services: dict[str, dict[str, Yaml]],
) -> None:
    assert _profiles(services[BRIDGE]) == set()


def test_demo_profile_starts_the_bridge_and_the_stub_speech_service(
    services: dict[str, dict[str, Yaml]],
) -> None:
    assert _started_by(services, "demo") == {BRIDGE, "speech-stub"}


def test_local_profile_starts_the_bridge_ollama_and_speaches(
    services: dict[str, dict[str, Yaml]],
) -> None:
    assert _started_by(services, "local") == {BRIDGE, "ollama", "speaches"}


def test_no_profile_starts_the_bridge_alone(services: dict[str, dict[str, Yaml]]) -> None:
    # The OpenClaw and GPU-speech deployments bring their own backends, so
    # plain `up` must still start one container and no more.
    assert {name for name, body in services.items() if not _profiles(body)} == {BRIDGE}


def test_demo_profile_pulls_no_third_party_image(
    services: dict[str, dict[str, Yaml]], repo_root: Path
) -> None:
    # "No model downloads, no API keys" also means no surprise registry pull:
    # every demo container runs the bridge image, built from this checkout.
    # Only one service may carry the `build:` block for a tag, so the others
    # are held to naming that same tag rather than to building it themselves.
    for name in sorted(_started_by(services, "demo")):
        assert services[name].get("image") == services[BRIDGE]["image"], (
            f"{name} must run the bridge image, not one pulled from a registry"
        )
        build = services[name].get("build")
        if build is None:
            continue
        assert isinstance(build, dict), f"{name}'s build: must be a mapping"
        assert build["context"] == ".", f"{name} must build from the repository root"
        assert (repo_root / str(build["dockerfile"])).is_file(), f"{name}'s Dockerfile is missing"


def test_no_two_services_build_the_same_image_tag(
    services: dict[str, dict[str, Yaml]],
) -> None:
    # Found by the stranger test on 2026-12-10, on the first documented
    # command: `bridge` and `speech-stub` both carried a `build:` block for
    # `onprem-jarvis-bridge:local`, Compose built them in parallel, and the
    # second export failed outright rather than overwriting the first:
    #   image "docker.io/library/onprem-jarvis-bridge:local": already exists
    # It is an error, not a silent overwrite, on Docker Desktop's containerd
    # image store, so `up --build` failed on any machine with no cached
    # image -- which is every stranger's. One builder per tag has nothing to
    # race against.
    builders: dict[str, list[str]] = {}
    for name, body in services.items():
        if isinstance(body.get("build"), dict):
            builders.setdefault(str(body.get("image")), []).append(name)
    for tag, names in sorted(builders.items()):
        assert len(names) == 1, f"{sorted(names)} all build {tag}; exactly one may"


def test_services_that_reuse_a_built_image_never_try_to_pull_it(
    services: dict[str, dict[str, Yaml]],
) -> None:
    # The other half of the fix above. A service naming a local-only tag with
    # no `build:` is one Compose would try to pull: that fails with no
    # network, and fetches someone else's image if the name is ever squatted.
    # It must also start after the service that builds the tag, or there is
    # no image to reuse on a first run.
    built = {
        str(body["image"]) for body in services.values() if isinstance(body.get("build"), dict)
    }
    for name, body in services.items():
        tag = str(body.get("image"))
        if "build" in body or tag not in built:
            continue
        assert body.get("pull_policy") == "never", (
            f"{name} reuses the locally built {tag} and must declare pull_policy: never"
        )
        depends = body.get("depends_on", [])
        assert isinstance(depends, list), f"{name}'s depends_on must be a list"
        builders = {
            other
            for other, body_other in services.items()
            if isinstance(body_other.get("build"), dict) and str(body_other.get("image")) == tag
        }
        assert builders <= {str(entry) for entry in depends}, (
            f"{name} must depend on {sorted(builders)} so {tag} exists before it starts"
        )


def test_speech_stub_declares_its_own_health_check(
    services: dict[str, dict[str, Yaml]],
) -> None:
    # Found by the stranger test on 2026-12-10. The stub runs the bridge's
    # image, so with no `healthcheck:` of its own it inherited the bridge's
    # HEALTHCHECK, which reads BRIDGE_PORT and probes /healthz. The stub
    # loads no `.env` and serves /health, so every probe died with
    # `KeyError: 'BRIDGE_PORT'` and `docker compose ps` showed the demo
    # permanently unhealthy while it was answering correctly. A stranger
    # cannot tell that apart from a broken demo.
    check = services["speech-stub"].get("healthcheck")
    assert isinstance(check, dict), (
        "speech-stub must declare a health check, or it inherits the bridge's"
    )
    probe = " ".join(str(part) for part in check.get("test", []))
    assert "/health" in probe and "/healthz" not in probe, (
        f"speech-stub must probe its own /health, not the bridge's: {probe}"
    )
    assert "STUB_SPEECH_PORT" in probe, (
        f"speech-stub must probe the port it was told to serve on: {probe}"
    )
    assert "BRIDGE_PORT" not in probe, (
        f"speech-stub has no BRIDGE_PORT; it loads no env_file: {probe}"
    )


def test_demo_profile_declares_no_gpu(services: dict[str, dict[str, Yaml]]) -> None:
    for name in sorted(_started_by(services, "demo")):
        present = GPU_KEYS & set(services[name])
        assert not present, f"{name} asks for hardware the demo must not need: {sorted(present)}"


def test_demo_profile_declares_no_external_api_dependency(
    services: dict[str, dict[str, Yaml]],
) -> None:
    for name in sorted(_started_by(services, "demo")):
        environment = services[name].get("environment", {})
        assert isinstance(environment, dict)
        for key, value in environment.items():
            assert not SECRET_SHAPE.search(key), f"{name} wants a credential: {key}"
            assert "://" not in str(value), f"{name} points off this machine: {key}={value}"


def test_compose_defines_no_secret_shaped_default(compose_text: str) -> None:
    offenders = [
        match.group(0)
        for match in INTERPOLATION.finditer(compose_text)
        if SECRET_SHAPE.search(match["name"]) and (match["default"] or "").strip()
    ]

    assert not offenders, (
        f"These interpolations ship a credential as a default: {offenders}. "
        "Leave the default empty and document the variable in .env.example."
    )


def test_every_service_binds_host_loopback_only(services: dict[str, dict[str, Yaml]]) -> None:
    # Nothing is published to the LAN: `tailscale serve` is the only front
    # door. A `ports:` key would be the way that silently stops being true.
    for name, body in services.items():
        assert body.get("network_mode") == "host", f"{name} must use host networking"
        assert "ports" not in body, f"{name} publishes ports; use host networking instead"


def test_stub_speech_mounts_files_that_exist(
    services: dict[str, dict[str, Yaml]], repo_root: Path
) -> None:
    # Docker creates a missing bind source as an empty directory, so a typo
    # here fails at runtime as "is a directory", far from its cause.
    mounts = services["speech-stub"].get("volumes", [])
    assert isinstance(mounts, list)
    sources = [str(mount).split(":", 1)[0] for mount in mounts]

    assert sources, "the stub has nothing mounted into it"
    for source in sources:
        assert (repo_root / source).is_file(), f"{source} is not a file in this repository"


#: The smallest an Opus clip of real sound can be at the stub's 0.6 s and
#: 24 kb/s. Pure digital silence costs almost nothing to encode -- the clip
#: that shipped until 2026-12-11 was 247 bytes -- so a size floor separates
#: the two without decoding anything. It is a proxy, and it is here because
#: it needs no ffmpeg and no audio library; see the test below for why a
#: proxy is worth having at all.
MIN_STUB_REPLY_BYTES: Final = 1024


def test_stub_reply_clip_is_not_silence(repo_root: Path) -> None:
    # Found by the stranger test on 2026-12-10, and worse than it reported.
    # The shipped clip was 247 bytes, 0.41 s, and `astats` put its peak level
    # at -inf: not a short reply, not a blip, but pure digital silence. The
    # README promised "you should see and hear" the stub's sentence.
    #
    # Why this matters more than a wording slip: the demo's whole job is to
    # prove playback works. With a silent clip a stranger whose audio is
    # broken and a stranger whose audio is fine hear exactly the same thing,
    # so the demo proves nothing it claims to -- and the integration test
    # cannot tell either, because it only asserts `audio_bytes > 0`.
    clip = repo_root / "deploy" / "bridge" / "stub_reply.ogg"

    assert clip.is_file(), f"{clip} is missing; the stub has nothing to reply with"
    assert clip.stat().st_size >= MIN_STUB_REPLY_BYTES, (
        f"{clip.name} is {clip.stat().st_size} bytes, which is about what silence costs. "
        f"Something audible must come out of the speaker or the demo proves nothing."
    )


def test_named_volumes_are_declared(
    compose: dict[str, Yaml], services: dict[str, dict[str, Yaml]]
) -> None:
    declared = compose.get("volumes", {})
    assert isinstance(declared, dict)
    for name, body in services.items():
        mounts = body.get("volumes", [])
        assert isinstance(mounts, list)
        for mount in mounts:
            source = str(mount).split(":", 1)[0]
            if not source.startswith((".", "/", "$")):
                assert source in declared, f"{name} mounts undeclared volume {source}"


def test_legacy_compose_path_forwards_to_the_root_file(legacy_compose_path: Path) -> None:
    # `scripts/` and the older runbooks still say
    # `-f deploy/bridge/compose.yaml`; that must keep working.
    document = legacy_compose_path.read_text(encoding="utf-8")

    assert "include:" in document
    assert "../../compose.yaml" in document
    assert "services:" not in document, "the legacy path must forward, not duplicate"


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
def test_docker_agrees_with_the_loader_about_services_and_profiles(
    services: dict[str, dict[str, Yaml]], repo_root: Path
) -> None:
    # `docker compose config` only reads and interpolates, so this needs no
    # daemon and no network. It is here to catch a mini_yaml misparse.
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--profile",
            "demo",
            "--profile",
            "local",
            "--profile",
            "tracing",
            "config",
            "--format",
            "json",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = json.loads(result.stdout)["services"]

    assert set(rendered) == set(services)
    for name, body in rendered.items():
        assert set(body.get("profiles", [])) == _profiles(services[name]), name
