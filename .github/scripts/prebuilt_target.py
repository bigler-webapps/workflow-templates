"""Strict, target-side execution of an already-built immutable image release.

This module is intentionally inert on import. It has no SSH, network, build,
credential acquisition, source checkout, or caller-selected Docker endpoint. A future
trusted caller must run it on the application target after authorization and
must supply all routing and scoped credential paths independently.
"""

from __future__ import annotations

from dataclasses import dataclass
import base64
import hashlib
import json
import math
import os
import posixpath
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from typing import Callable, Mapping, Protocol

import prebuilt_release_compose as release_compose
import release_manifest

if os.name != "nt":
    import fcntl


MAX_CONTROL_BYTES = 256 * 1024
MAX_METADATA_BYTES = 1024 * 1024
MAX_COMMAND_SECONDS = 300.0
MAX_DEPLOY_SECONDS = 1800.0
MAX_SERVICES = 32
COMPOSE_PARSER_VERSION = "6.0.5"
_PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}\Z")
_ENVIRONMENTS = {"staging": "refs/heads/develop", "production": "refs/heads/main"}
_HPC_REPOSITORY = "bigler-webapps/hpc-bridge"
_SERVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_NAME_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_REGISTRY_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_IMAGE = re.compile(_REGISTRY_LABEL + r"(?:\." + _REGISTRY_LABEL + r")*(?::[1-9][0-9]{0,4})?/"
                    + _NAME_COMPONENT + r"(?:/" + _NAME_COMPONENT + r")*@sha256:[0-9a-f]{64}\Z")
_CONTAINER_ID = re.compile(r"[0-9a-f]{12,64}\Z")
_SAFE_COMPOSE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.ya?ml\Z")
_ENV_KEYS = {"PATH", "HOME", "LANG", "LC_ALL", "DOCKER_CONFIG"}
_DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
_PROCESS_READER_GATE = threading.Lock()
_DEPLOYED_COMPOSE = "compose.json"
# Recovery startup gate (WM-INF-117). The contract is stack_recovery's: a service that restarts automatically starts only behind a
# wrapper that waits for the host-wide project gate file to read "open", and the recovery tooling recognises it by the entrypoint
# marker and the read-only gate mount. The gate part is fixed by this reviewed code, never taken from a compose control or the host.
_GATE_STATE_ROOT = Path("/var/lib/webapp-recovery")
_GATE_TARGET = "/run/webapp-recovery"
_GATE_MARKER = "webapp-recovery-gate-v1"
_GATE_SKIPPED_SERVICE = "db"  # recovery never gates the database container
_ONE_SHOT_NAME_MAX = 30  # "one_shot_running_" plus the name stays within the 48-character receipt code shape
# A service with a healthcheck is still `starting` right after `up` (a java engine takes up to its start_period). The deployment waits for
# it, bounded, instead of failing on a state every healthy start passes through; `unhealthy` and every other state fail at once.
HEALTH_WAIT_SECONDS = 180.0
HEALTH_POLL_SECONDS = 3.0
_GATE_STATE_MAX_BYTES = 4096  # the reader of stack_recovery refuses a larger state file
_IMAGE_COMMAND_TEMPLATE = "{{json .Config.Entrypoint}}\n{{json .Config.Cmd}}\n"
_RENDER_OVERRIDE = "override.yaml"
_INSPECT_TEMPLATE = (
    "{{json .Config.Image}}\n{{json .State.Status}}\n"
    "{{json .State.Restarting}}\n{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}}\n"
    '{{json (index .Config.Labels "com.docker.compose.project")}}\n'
    '{{json (index .Config.Labels "com.docker.compose.service")}}\n'
    '{{json (index .Config.Labels "com.docker.compose.project.working_dir")}}\n'
    '{{json (index .Config.Labels "com.docker.compose.project.config_files")}}\n'
)


class PrebuiltTargetError(RuntimeError):
    """A fixed, non-sensitive execution failure code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ComposeControl:
    filename: str
    sha256: str


@dataclass(frozen=True)
class HostMount:
    """An exact host directory bind approved by the trusted target policy."""

    service: str
    source: str
    destination: str
    mode: str


@dataclass(frozen=True)
class TargetSpec:
    """Trusted target capabilities; no field is read from a release artifact.

    ``application_dir`` is an existing target project directory. ``compose``
    lists its reviewed non-secret YAML controls and externally bound SHA-256s.
    ``image_services`` receive the selected manifest image. ``sidecar_images``
    maps all other expected services to exact digest-pinned references. The
    runtime env file is provider-created and only stat-checked; this API never
    opens it. Docker config and temporary parent are existing private dirs.
    """

    project_name: str
    environment: str
    application_dir: str
    compose: tuple[ComposeControl, ...]
    image_services: tuple[str, ...]
    sidecar_images: tuple[tuple[str, str], ...]
    runtime_env_path: str
    docker_config_dir: str
    temporary_parent: str
    migrate_service: str | None = None
    # WM-INF-122: further released images and one-shot helpers, both optional (a single-image target is unchanged).
    # ``additional_image_services`` are (service, manifest key, image namespace) triples: the service receives
    # ``output.additional_images[key]`` and the namespace is the trusted one the manifest digest must belong to.
    # ``one_shot_services`` are services of the reviewed controls that run once and exit (restart "no"); they pass when they
    # have exited with code 0 and fail the deployment by name otherwise. Every other service must keep running.
    additional_image_services: tuple[tuple[str, str, str], ...] = ()
    one_shot_services: tuple[str, ...] = ()
    host_mounts: tuple[HostMount, ...] = ()


@dataclass(frozen=True)
class DeploymentResult:
    """Safe immutable evidence returned only after observed container checks."""

    image: str
    project_name: str
    environment: str
    source_repository: str
    source_sha: str
    run_id: int
    attempt: int
    services: tuple[str, ...]
    migrated: bool
    compose_sha256: str | None = None  # the release file that was used; None for the pinned files
    # "release" or "approved" (pinned, the image carries no file); None without a policy or in shadow mode.
    compose_source: str | None = None


@dataclass(frozen=True)
class _CommandResult:
    returncode: int
    stdout: bytes


@dataclass(frozen=True)
class _Rendered:
    """One rendered and checked service set; `temporary` files live until the model reload succeeded."""

    config: dict
    config_raw: bytes
    released: dict[str, str]
    wanted_images: dict[str, str]
    expected_services: set[str]
    health_required: set[str]
    compose_base: tuple[str, ...]
    temporary: tuple[Path, ...]


class _Executor(Protocol):
    def run(self, argv: tuple[str, ...], *, cwd: str, env: Mapping[str, str],
            timeout: float, capture: bool = False) -> _CommandResult: ...


def _fail(code: str) -> None:
    raise PrebuiltTargetError(code) from None


def _plain_text(value: object, pattern: re.Pattern[str]) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _release_ref_allowed(environment: str, repository: str, ref: object) -> bool:
    return type(ref) is str and (ref == _ENVIRONMENTS[environment] or (
        environment == "production" and repository == _HPC_REPOSITORY
        and ref.startswith("refs/tags/") and release_manifest.valid_source_ref(repository, ref)))


def _valid_pinned_image(value: object) -> bool:
    """Shared canonical image/namespace/port boundary for target policy."""
    if not _plain_text(value, _IMAGE) or len(value.partition('@')[0]) > 255:
        return False
    registry = value.partition('/')[0]
    return ':' not in registry or int(registry.rsplit(':', 1)[1]) <= 65535


def _absolute_path(value: object) -> Path:
    if type(value) is not str or not value or len(value) > 4096:
        _fail("target_path_invalid")
    if any(ord(char) < 0x20 or ord(char) == 0x7f for char in value) or any(char in value for char in "\r\n;&|`$<>\"'"):
        _fail("target_path_invalid")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or value != os.path.normpath(value):
        _fail("target_path_invalid")
    return path


def _validate_target(target: object, expected: object) -> tuple[Path, Path, Path, Path, tuple[tuple[str, str], ...]]:
    if type(target) is not TargetSpec:
        _fail("target_spec_invalid")
    if not _plain_text(target.project_name, _PROJECT):
        _fail("project_invalid")
    if type(target.environment) is not str or target.environment not in _ENVIRONMENTS:
        _fail("environment_invalid")
    if type(expected) is not release_manifest.ReleaseIdentity:
        _fail("expected_identity_invalid")
    try:
        release_manifest._validate_identity(expected)
    except release_manifest.ManifestError:
        _fail("expected_identity_invalid")
    if (len(expected.repository) > 256 or len(expected.workflow) > 256
            or not 0 < expected.run_id <= 2**63-1 or not 0 < expected.attempt <= 2**31-1):
        _fail("expected_identity_invalid")
    if not _release_ref_allowed(target.environment, expected.repository, expected.ref):
        _fail("environment_ref_mismatch")
    app = _absolute_path(target.application_dir)
    runtime = _absolute_path(target.runtime_env_path)
    docker_config = _absolute_path(target.docker_config_dir)
    temp_parent = _absolute_path(target.temporary_parent)
    if "," in str(temp_parent):
        _fail("target_path_invalid")
    if any(path == app or app in path.parents for path in (runtime, docker_config, temp_parent)):
        _fail("runtime_scope_invalid")
    if runtime == docker_config / "config.json":
        _fail("runtime_scope_invalid")
    if type(target.compose) is not tuple or not 1 <= len(target.compose) <= 8:
        _fail("compose_controls_invalid")
    names: list[str] = []
    for control in target.compose:
        if type(control) is not ComposeControl or not _plain_text(control.filename, _SAFE_COMPOSE):
            _fail("compose_controls_invalid")
        if control.filename in (".", "..") or "/" in control.filename or "\\" in control.filename:
            _fail("compose_controls_invalid")
        if not _plain_text(control.sha256, _HASH):
            _fail("compose_hash_invalid")
        names.append(control.filename)
    if len(set(names)) != len(names):
        _fail("compose_controls_duplicate")
    if type(target.image_services) is not tuple or not 1 <= len(target.image_services) <= MAX_SERVICES:
        _fail("image_services_invalid")
    if any(not _plain_text(name, _SERVICE) for name in target.image_services):
        _fail("image_services_invalid")
    if len(set(target.image_services)) != len(target.image_services):
        _fail("service_duplicate")
    if type(target.sidecar_images) is not tuple or len(target.sidecar_images) > MAX_SERVICES:
        _fail("sidecar_services_invalid")
    sidecars: list[tuple[str, str]] = []
    for item in target.sidecar_images:
        if type(item) is not tuple or len(item) != 2:
            _fail("sidecar_services_invalid")
        service, image = item
        if not _plain_text(service, _SERVICE) or not _valid_pinned_image(image):
            _fail("sidecar_image_invalid")
        sidecars.append((service, image))
    sidecar_names = [service for service, _ in sidecars]
    if len(set(sidecar_names)) != len(sidecar_names) or set(sidecar_names) & set(target.image_services):
        _fail("service_conflict")
    if not target.image_services and not sidecars:
        _fail("service_shape_empty")
    additional = target.additional_image_services
    if type(additional) is not tuple or len(additional) > release_manifest.MAX_ADDITIONAL_IMAGES:
        _fail("additional_services_invalid")
    additional_names: list[str] = []
    for item in additional:
        if type(item) is not tuple or len(item) != 3:
            _fail("additional_services_invalid")
        service, key, namespace = item
        if (not _plain_text(service, _SERVICE) or not _plain_text(key, release_manifest._ADDITIONAL_KEY)
                or not _plain_text(namespace, release_manifest._IMAGE_NAMESPACE) or len(namespace) > 256):
            _fail("additional_services_invalid")
        additional_names.append(service)
    try:
        release_manifest.checked_additional_namespaces({item[1]: item[2] for item in additional})
    except release_manifest.ManifestError:
        _fail("additional_services_invalid")
    if (len({item[1] for item in additional}) != len(additional) or len(set(additional_names)) != len(additional_names)
            or set(additional_names) & (set(target.image_services) | set(sidecar_names))):
        _fail("service_conflict")
    if len(target.image_services) + len(additional_names) + len(sidecars) > MAX_SERVICES:
        _fail("service_count_invalid")
    if target.migrate_service is not None and (
        type(target.migrate_service) is not str or target.migrate_service not in target.image_services
    ):
        _fail("migrate_service_invalid")
    expected_services = tuple(sorted((*target.image_services, *additional_names, *sidecar_names)))
    if not expected_services:
        _fail("service_shape_empty")
    one_shot = target.one_shot_services
    if type(one_shot) is not tuple or len(one_shot) > MAX_SERVICES:
        _fail("one_shot_services_invalid")
    for name in one_shot:
        # The failure code names the service, so the name must fit the fixed code vocabulary of the entry receipt.
        if not _plain_text(name, _SERVICE) or len(name) > _ONE_SHOT_NAME_MAX or name not in expected_services:
            _fail("one_shot_services_invalid")
        if name == target.migrate_service or name == _GATE_SKIPPED_SERVICE:
            _fail("one_shot_services_invalid")
    if len(set(one_shot)) != len(one_shot):
        _fail("one_shot_services_invalid")
    if type(target.host_mounts) is not tuple or len(target.host_mounts) > 32:
        _fail("host_mounts_invalid")
    destinations = set()
    for mount in target.host_mounts:
        if (type(mount) is not HostMount or mount.service not in expected_services
                or type(mount.mode) is not str or mount.mode not in ("ro", "rw")):
            _fail("host_mounts_invalid")
        source = _absolute_path(mount.source)
        if (type(mount.destination) is not str or not mount.destination.startswith("/")
                or posixpath.normpath(mount.destination) != mount.destination
                or any(ord(c) < 32 or ord(c) == 127 or c in "\\;&|`$<>\"'" for c in mount.destination)):
            _fail("host_mounts_invalid")
        destination = PurePosixPath(mount.destination)
        gate = PurePosixPath(_GATE_TARGET)
        if (destination == gate or gate in destination.parents or destination in gate.parents
                or destination == PurePosixPath("/")):
            _fail("host_mounts_invalid")
        protected = (app, runtime.parent, docker_config, temp_parent, Path("/run"),
                     Path("/var/run"), Path("/var/lib/webapp-recovery"), Path("/etc"))
        if any(source == path or source in path.parents or path in source.parents for path in protected):
            _fail("host_mount_scope_invalid")
        if (mount.service, mount.destination) in destinations:
            _fail("host_mounts_invalid")
        destinations.add((mount.service, mount.destination))
    return app, runtime, docker_config, temp_parent, tuple(sorted(sidecars))


def _identity(path: Path, *, kind: str, required_mode: int | None = None) -> tuple[int, int, int, int, int, int]:
    try:
        info = path.lstat()
    except Exception:
        _fail("target_path_missing")
    if stat.S_ISLNK(info.st_mode):
        _fail("target_symlink_rejected")
    if kind == "dir" and not stat.S_ISDIR(info.st_mode):
        _fail("target_directory_invalid")
    if kind == "file" and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        _fail("target_file_invalid")
    if os.name != "nt":
        if info.st_uid != os.geteuid():
            _fail("target_owner_invalid")
        if stat.S_IMODE(info.st_mode) & 0o022:
            _fail("target_mode_invalid")
        if required_mode is not None and stat.S_IMODE(info.st_mode) != required_mode:
            _fail("target_mode_invalid")
    # Creating our own child changes directory size/mtime, not its identity.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_size if kind == "file" else 0, info.st_mtime_ns if kind == "file" else 0)


def _no_symlink_ancestors(path: Path) -> None:
    cursor = Path(path.anchor)
    for part in path.parts[1:]:
        cursor = cursor / part
        try:
            info = cursor.lstat()
        except Exception:
            _fail("target_path_missing")
        if stat.S_ISLNK(info.st_mode):
            _fail("target_symlink_rejected")


def _read_control(path: Path, expected_hash: str) -> tuple[tuple[int, int, int, int, int, int], bytes]:
    before = _identity(path, kind="file")
    if before[4] > MAX_CONTROL_BYTES:
        _fail("compose_control_too_large")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino, opened.st_mode, opened.st_uid,
                    opened.st_size, opened.st_mtime_ns) != before:
                _fail("compose_control_changed")
            payload = stream.read(MAX_CONTROL_BYTES + 1)
    except PrebuiltTargetError:
        raise
    except Exception:
        _fail("compose_control_unreadable")
    after = _identity(path, kind="file")
    if before != after or len(payload) != before[4] or hashlib.sha256(payload).hexdigest() != expected_hash:
        _fail("compose_control_changed")
    return before, payload


def _private_inputs(target: TargetSpec, app: Path, runtime: Path, docker_config: Path,
                    temp_parent: Path) -> tuple[dict[Path, tuple[int, int, int, int, int, int]], dict[Path, bytes]]:
    for directory in (app, docker_config, temp_parent, runtime.parent):
        _no_symlink_ancestors(directory)
    snapshots: dict[Path, tuple[int, int, int, int, int, int]] = {}
    for directory in (app, docker_config, temp_parent, runtime.parent):
        snapshots[directory] = _identity(directory, kind="dir")
    for mount in target.host_mounts:
        path = Path(mount.source)
        _no_symlink_ancestors(path)
        try:
            info = path.lstat()
        except OSError:
            _fail("target_path_missing")
        if not stat.S_ISDIR(info.st_mode):
            _fail("target_directory_invalid")
        snapshots[path] = (info.st_dev, info.st_ino, info.st_mode, info.st_uid, 0, 0, "host_mount")
    # Runtime values are deliberately never opened or read.
    snapshots[runtime] = _identity(runtime, kind="file", required_mode=0o600)
    _identity(docker_config, kind="dir", required_mode=0o700)
    _identity(temp_parent, kind="dir", required_mode=0o700)
    _identity(runtime.parent, kind="dir", required_mode=0o700)
    # This is an explicit, provider-created registry profile. An empty Docker
    # config can auto-detect a host keychain; no helpers/plugins are accepted.
    controls: dict[Path, bytes] = {}
    for control in target.compose:
        path = app / control.filename
        _no_symlink_ancestors(path)
        snapshot, payload = _read_control(path, control.sha256)
        _validate_compose_control(payload)
        snapshots[path] = snapshot
        controls[path] = payload
    snapshots[docker_config / "config.json"] = _docker_profile(docker_config)
    return snapshots, controls


def _validate_rendered_mounts(config: dict, target: TargetSpec) -> None:
    """Require exact reviewed binds and reject named-volume bind drivers."""
    volumes = config.get("volumes", {})
    if type(volumes) is not dict:
        _fail("compose_mounts_invalid")
    for volume in volumes.values():
        if (type(volume) is not dict or volume.get("driver_opts")
                or volume.get("external") or volume.get("driver", "local") != "local"):
            _fail("compose_mounts_invalid")
    expected = {(m.service, m.source, m.destination, m.mode == "ro") for m in target.host_mounts}
    observed = set()
    for service, body in config["services"].items():
        if type(body) is not dict:
            _fail("compose_mounts_invalid")
        mounts = body.get("volumes", [])
        if type(mounts) is not list:
            _fail("compose_mounts_invalid")
        for mount in mounts:
            if type(mount) is not dict:
                _fail("compose_mounts_invalid")
            destination = mount.get("target")
            if type(destination) is not str:
                _fail("compose_mounts_invalid")
            destination_path = PurePosixPath(destination)
            gate = PurePosixPath(_GATE_TARGET)
            if destination_path == gate or gate in destination_path.parents or destination_path in gate.parents:
                _fail("compose_mounts_invalid")
            if mount.get("type") == "volume":
                continue
            if mount.get("type") != "bind":
                _fail("compose_mounts_invalid")
            if set(mount) - {"type", "source", "target", "read_only", "bind"}:
                _fail("compose_mounts_invalid")
            options = mount.get("bind", {})
            read_only = mount.get("read_only", False)
            if (type(options) is not dict or set(options) - {"create_host_path"}
                    or options.get("create_host_path") is not False
                    or type(read_only) is not bool):
                _fail("compose_mounts_invalid")
            if type(mount.get("source")) is not str or type(mount.get("target")) is not str:
                _fail("compose_mounts_invalid")
            item = (service, mount.get("source"), mount.get("target"), read_only)
            if item not in expected or item in observed:
                _fail("compose_mounts_mismatch")
            observed.add(item)
    if observed != expected:
        _fail("compose_mounts_mismatch")


def _gate_state_file(project: str) -> Path:
    return _GATE_STATE_ROOT / "gates" / project / "gate"


def _require_gate_state(project: str, recovery: object | None = None) -> bool:
    """The project's gate state file exists and reads `open`; this API never writes it.

    The format is stack_recovery's (`read_startup_gate` / `_write_startup_gate`): a first line that is the state (`open` or `blocked`),
    then one JSON object naming the project. Read the same way: no symlink, a regular file, not group/other writable, at most 4096
    bytes, state in {open, blocked}, metadata a dict whose `project` is this project; the gate directory must not be world-writable
    (recovery refuses that too). The file is opened non-blocking so a FIFO placed there cannot hang a deploy. Owner checks stay with
    the recovery tooling.
    A `blocked` gate means a recovery is unresolved: gated containers would wait while the old ones are already replaced."""
    path = _gate_state_file(project)
    try:
        _no_symlink_ancestors(path.parent)
        directory = path.parent.lstat()
        if not stat.S_ISDIR(directory.st_mode) or (os.name != "nt" and directory.st_mode & 0o002):
            raise ValueError()
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _GATE_STATE_MAX_BYTES:
                raise ValueError()
            if os.name != "nt" and info.st_mode & 0o022:
                raise ValueError()
            raw = stream.read(_GATE_STATE_MAX_BYTES + 1)
        if len(raw) > _GATE_STATE_MAX_BYTES:
            raise ValueError()
        state, metadata = raw.decode("utf-8", errors="strict").split("\n", 1)
        data = json.loads(metadata)
        if state not in ("open", "blocked") or type(data) is not dict or data.get("project") != project:
            raise ValueError()
    except BaseException:  # an absent directory, a symlink anywhere on the path, an unreadable or malformed file: one fixed code
        _fail("startup_gate_missing")
    if state == "blocked":
        try:
            admitted = recovery is not None and recovery.admit() is True
        except BaseException:
            admitted = False
        if not admitted:
            _fail("startup_gate_blocked")
        return True
    return False


def _gate_script(argv: list[str]) -> str:
    """The wrapper of stack_recovery.gated_compose_override, byte for byte (the `$` doubling is Compose's literal-dollar escape)."""
    return ("set -eu\ntrap 'exit 143' TERM INT\nwhile :; do\n"
            "  gate_state=blocked\n"
            f"  IFS= read -r gate_state < {_GATE_TARGET}/gate || gate_state=blocked\n"
            "  [ \"$gate_state\" = open ] && break\n  sleep 1\ndone\nexec " + shlex.join(argv)).replace("$", "$$")


def _argv_list(value: object, *, rendered: bool = False) -> list[str]:
    """A command as a list of plain strings. `rendered` values come from `compose config` output, which writes a literal `$` as `$$`:
    they are un-escaped here because the gate script doubles every `$` once itself (an image's command is already raw)."""
    if value is None:
        return []
    if type(value) is not list or any(type(item) is not str or not item or "\0" in item for item in value):
        _fail("gate_command_unavailable")
    return [item.replace("$$", "$") for item in value] if rendered else list(value)


def _check_image_labels(services: dict, run, error: type) -> None:
    """Check each rendered digest before activation, including services without a restart gate."""
    for reference in dict.fromkeys(service["image"] for service in services.values()):
        raw = run(_DOCKER + ("image", "inspect", "--format", "{{json .Config.Labels}}\n", reference),
                  capture=True)
        # Docker Engine 29 adds one newline after the template's own.
        if raw.endswith(b"\n\n"):
            raw = raw[:-1]
        if not raw.endswith(b"\n") or raw.count(b"\n") != 1:
            raise error("command_metadata_invalid")
        labels = _safe_json(raw)
        if labels is None:
            continue
        if type(labels) is not dict or any(type(value) is not str for value in labels.values()):
            raise error("command_metadata_invalid")
        if any(key.lower().startswith(("traefik.", "backup.")) for key in labels):
            raise error("compose_banned_setting")


def _gated_configuration(config: dict, project: str, image_command) -> dict:
    """Return the canonical configuration with every automatically restarting service behind the startup gate.

    `image_command(image)` returns the (entrypoint, cmd) of an already pulled image. A service keeps the entrypoint and command it
    would have run: the compose values when set (an entrypoint override clears the image command, as Docker does), else the
    image's. Services without a restart policy, and the database service, are left exactly as rendered."""
    services = config["services"]
    result = {key: value for key, value in config.items() if key != "services"}
    result["services"] = {}
    for name, service in services.items():
        policy = service.get("restart")
        if policy is None:
            # Compose also derives the container's restart policy from deploy.restart_policy.condition.
            deploy = service.get("deploy")
            restart_policy = deploy.get("restart_policy") if type(deploy) is dict else None
            condition = restart_policy.get("condition") if type(restart_policy) is dict else None
            policy = None if condition in (None, "none") else condition
        if name == _GATE_SKIPPED_SERVICE or policy in (None, "no"):
            result["services"][name] = service
            continue
        image = service.get("image")
        if type(image) is not str:
            _fail("gate_command_unavailable")
        entrypoint = _argv_list(service.get("entrypoint"), rendered=True) if service.get("entrypoint") is not None else None
        command = _argv_list(service.get("command"), rendered=True) if service.get("command") is not None else None
        if entrypoint is None:
            image_entrypoint, image_cmd = image_command(image)
            entrypoint = image_entrypoint
            if command is None:
                command = image_cmd
        elif command is None:
            command = []
        argv = [*entrypoint, *command]
        if not argv:
            _fail("gate_command_unavailable")
        gated = dict(service)
        gated["entrypoint"] = ["/bin/sh", "-c", _gate_script(argv), _GATE_MARKER]
        gated["command"] = []
        volumes = service.get("volumes")
        if volumes is not None and type(volumes) is not list:
            _fail("gate_command_unavailable")
        gated["volumes"] = [*(volumes or []), {
            "type": "bind", "source": str(_GATE_STATE_ROOT / "gates" / project), "target": _GATE_TARGET,
            "read_only": True, "bind": {"create_host_path": False}}]
        result["services"][name] = gated
    return result


def _validate_compose_control(raw: bytes):
    """Parse only reviewed controls; never resolve YAML/Compose file references."""
    try:
        import yaml
        if yaml.__version__ != COMPOSE_PARSER_VERSION:
            _fail("compose_parser_unavailable")
    except ImportError:
        _fail("compose_parser_unavailable")
    try:
        text = raw.decode("utf-8", errors="strict")
        depth = 0
        events = yaml.parse(text, Loader=yaml.SafeLoader)
        try:
            for count, event in enumerate(events, 1):
                if (count > 4096 or isinstance(event, yaml.AliasEvent)
                        or getattr(event, "anchor", None) is not None or getattr(event, "tag", None) is not None):
                    _fail("compose_control_invalid")
                if isinstance(event, (yaml.MappingStartEvent,yaml.SequenceStartEvent)):
                    depth += 1
                    if depth > 64: _fail("compose_control_invalid")
                elif isinstance(event, (yaml.MappingEndEvent,yaml.SequenceEndEvent)):
                    depth -= 1
        finally:
            events.close()
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        def mapping(node):
            if not isinstance(node,yaml.MappingNode): _fail("compose_control_invalid")
            result = {}
            for key,value in node.value:
                if (not isinstance(key,yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str" or key.value in result):
                    _fail("compose_control_invalid")
                result[key.value] = value
            return result
        # Check duplicate/non-string keys throughout the document, without
        # constructing tagged Python values or invoking any YAML constructor.
        pending = [root]
        while pending:
            node = pending.pop()
            if isinstance(node,yaml.MappingNode): pending.extend(mapping(node).values())
            elif isinstance(node,yaml.SequenceNode): pending.extend(node.value)
        top = mapping(root)
        if "include" in top: _fail("compose_external_reference")
        if "services" in top:
            for service in mapping(top["services"]).values():
                if set(mapping(service)) & {"extends","env_file","label_file"}:
                    _fail("compose_external_reference")
        for kind in ("configs","secrets"):
            if kind in top:
                for declaration in mapping(top[kind]).values():
                    if "file" in mapping(declaration): _fail("compose_external_reference")
    except PrebuiltTargetError:
        raise
    except BaseException:
        _fail("compose_control_invalid")


def _docker_profile(directory: Path):
    try:
        with os.scandir(directory) as entries:
            names = []
            for entry in entries:
                names.append(entry.name)
                if len(names) > 1:
                    _fail("docker_profile_invalid")
        if names != ["config.json"]:
            _fail("docker_profile_invalid")
        path = directory / "config.json"
        before = _identity(path, kind="file", required_mode=0o600)
        if before[4] > 16384:
            _fail("docker_profile_invalid")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_size, info.st_mtime_ns) != before:
                _fail("docker_profile_invalid")
            raw = stream.read(16385)
        if _identity(path, kind="file", required_mode=0o600) != before or len(raw) != before[4]:
            _fail("docker_profile_invalid")
        value = _safe_json(raw, max_bytes=16384)
        if type(value) is not dict or set(value) != {"auths"}:
            _fail("docker_profile_invalid")
        auths = value["auths"]
        if type(auths) is not dict or set(auths) != {"ghcr.io"}:
            _fail("docker_profile_invalid")
        entry = auths["ghcr.io"]
        if type(entry) is not dict or set(entry) not in (set(), {"auth"}):
            _fail("docker_profile_invalid")
        if entry:
            credential = entry["auth"]
            if type(credential) is not str or not 1 <= len(credential) <= 4096:
                _fail("docker_profile_invalid")
            decoded = base64.b64decode(credential, validate=True)
            username, separator, token = decoded.partition(b":")
            if not separator or not username or not token or any(c < 32 or c == 127 for c in decoded):
                _fail("docker_profile_invalid")
        # Return metadata only; never hash, return or log credential contents.
        return before
    except BaseException:
        _fail("docker_profile_invalid")


def _check_snapshots(snapshots: Mapping[Path, tuple[int, int, int, int, int, int]]) -> None:
    for path, expected in snapshots.items():
        if len(expected) == 7 and expected[-1] == "host_mount":
            _no_symlink_ancestors(path)
            try:
                info = path.lstat()
            except OSError:
                _fail("target_path_missing")
            if (not stat.S_ISDIR(info.st_mode) or
                    (info.st_dev, info.st_ino, info.st_mode, info.st_uid, 0, 0) != expected[:6]):
                _fail("target_path_replaced")
            continue
        kind = "dir" if path.is_dir() else "file"
        if _identity(path, kind=kind) != expected:
            _fail("target_path_replaced")


def _safe_json(raw: bytes, *, max_bytes: int = MAX_METADATA_BYTES) -> object:
    if type(raw) is not bytes or len(raw) > max_bytes:
        _fail("command_metadata_invalid")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                _fail("command_metadata_duplicate")
            result[key] = value
        return result
    try:
        return json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=pairs,
                          parse_constant=lambda _: _fail("command_metadata_invalid"))
    except PrebuiltTargetError:
        raise
    except Exception:
        _fail("command_metadata_invalid")


class _SubprocessExecutor:
    """Fixed argv adapter with suppressed diagnostics and bounded metadata."""

    def run(self, argv: tuple[str, ...], *, cwd: str, env: Mapping[str, str],
            timeout: float, capture: bool = False) -> _CommandResult:
        if type(argv) is not tuple or not argv or any(type(part) is not str for part in argv):
            _fail("command_invalid")
        if not _finite_number(timeout) or timeout <= 0:
            _fail("deadline_exceeded")
        timeout = min(MAX_COMMAND_SECONDS, float(timeout))
        process = None
        chunks: list[bytes] = []
        total = 0
        overflow = threading.Event()
        reader = None
        reader_started = False
        reader_reserved = False
        end = time.monotonic() + timeout
        try:
            if capture:
                if not _PROCESS_READER_GATE.acquire(blocking=False):
                    _fail("command_reader_busy")
                reader_reserved = True
            process = subprocess.Popen(
                argv, cwd=cwd, env=dict(env), shell=False, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, close_fds=True, bufsize=0,
            )
            if capture:
                def drain():
                    nonlocal total
                    try:
                        while True:
                            chunk = process.stdout.read(8192)
                            if not chunk:
                                return
                            total += len(chunk)
                            if total > MAX_METADATA_BYTES:
                                overflow.set()
                                return
                            chunks.append(chunk)
                    except BaseException:
                        overflow.set()
                    finally:
                        _PROCESS_READER_GATE.release()
                reader = threading.Thread(target=drain, daemon=True)
                reader.start()
                reader_started = True
            while process.poll() is None:
                if overflow.is_set():
                    process.kill()
                    try:
                        process.wait(timeout=max(0.0, min(1.0, end-time.monotonic())))
                    except subprocess.TimeoutExpired:
                        pass
                    _fail("command_metadata_too_large")
                if time.monotonic() >= end:
                    process.kill()
                    try:
                        process.wait(timeout=0)
                    except subprocess.TimeoutExpired:
                        pass
                    _fail("command_timeout")
                time.sleep(min(0.02, max(0.001, end - time.monotonic())))
            process.wait(timeout=max(0.0, end-time.monotonic()))
            if reader is not None:
                reader.join(timeout=max(0.0, min(.5, end-time.monotonic())))
            if overflow.is_set() or total > MAX_METADATA_BYTES or (reader and reader.is_alive()):
                _fail("command_metadata_too_large")
            if time.monotonic() >= end:
                _fail("command_timeout")
            return _CommandResult(process.returncode, b"".join(chunks))
        except PrebuiltTargetError:
            raise
        except BaseException:
            _fail("command_failed")
        finally:
            if reader_reserved and not reader_started:
                _PROCESS_READER_GATE.release()
            if process is not None:
                try:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=1)
                except BaseException:
                    pass
                for handle in (getattr(process, "stdout", None), getattr(process, "stderr", None), getattr(process, "stdin", None)):
                    if handle is not None:
                        try:
                            handle.close()
                        except BaseException:
                            pass
            if reader_started and reader is not None:
                reader.join(timeout=.05)


def _one_shot_code(kind: str, service: str) -> str:
    """The deployment failure that names a one-shot service (fixed vocabulary plus a name of the reviewed target)."""
    return f"one_shot_{kind}_" + service.replace("-", "_")


def _one_shot_state_code(service: str, state: object, exit_code: object) -> str | None:
    """None when the one-shot container has exited with code 0; else the code of its failure."""
    if state == "exited" and type(exit_code) is int and exit_code == 0:
        return None
    if state in ("running", "restarting", "created", "paused"):
        return _one_shot_code("running", service)
    return _one_shot_code("failed", service)


def _named_one_shot_failure(raw: bytes, services: set[str], project: str, one_shot: frozenset[str]) -> str | None:
    """Best effort after a failed `up`: the code of a declared one-shot service that failed, else None."""
    try:
        for row in _ps_rows(raw):
            service = row.get("Service")
            if type(service) is str and service in one_shot and row.get("Project") == project and service in services:
                code = _one_shot_state_code(service, row.get("State"), row.get("ExitCode"))
                if code is not None and row.get("State") == "exited":
                    return code
    except BaseException:
        return None
    return None


def _decode_ps(raw: bytes, services: set[str], project: str,
               one_shot: frozenset[str] = frozenset()) -> dict[str, tuple[str, str, str]]:
    rows = _ps_rows(raw)
    seen: dict[str, tuple[str, str, str]] = {}
    health_pending = False
    # Compose adds fields between versions (Image, Labels, Networks, Status, ...). Only the keys read below are trusted and
    # validated; every other key is ignored, never interpreted or echoed. Duplicate keys were rejected by _safe_json.
    for row in rows:
        if type(row) is not dict:
            _fail("compose_ps_invalid")
        cid, service, state, health = (row.get("ID"), row.get("Service"), row.get("State"), row.get("Health"))
        if (type(cid) is not str or not _CONTAINER_ID.fullmatch(cid) or type(service) is not str
                or service not in services or row.get("Project") != project):
            _fail("compose_ps_identity_invalid")
        if service in one_shot:
            code = _one_shot_state_code(service, state, row.get("ExitCode"))
            if code is not None:
                _fail(code)
        elif (state != "running" or health not in ("", None, "healthy", "starting")
                or ("ExitCode" in row and (type(row["ExitCode"]) is not int or row["ExitCode"] != 0))):
            _fail("compose_ps_state_invalid")
        elif health == "starting":
            # Not a failure yet: reported only when every other row is sound, so that a real failure wins over the wait.
            health_pending = True
        if service in seen or cid in {value[0] for value in seen.values()}:
            _fail("compose_ps_duplicate_service")
        seen[service] = (cid, state, health or "")
    if set(seen) != services:
        _fail("compose_ps_coverage_invalid")
    if health_pending:
        _fail("compose_ps_health_pending")
    return seen


def _pause(seconds: float) -> None:
    time.sleep(seconds)


def _ps_rows(raw: bytes) -> list:
    if type(raw) is not bytes or len(raw) > MAX_METADATA_BYTES:
        _fail("compose_ps_invalid")
    try:
        text = raw.decode("utf-8", errors="strict")
    except Exception:
        _fail("compose_ps_invalid")
    if text.lstrip().startswith("["):
        rows = _safe_json(raw)
    else:
        # Compose v2 emits one JSON object per line. Mixed forms and duplicate
        # keys are rejected; the final newline is part of the accepted shape.
        if not text or not text.endswith("\n"):
            _fail("compose_ps_invalid")
        rows = []
        for line in text.splitlines():
            if not line:
                _fail("compose_ps_invalid")
            row = _safe_json(line.encode("utf-8"))
            if type(row) is not dict:
                _fail("compose_ps_invalid")
            rows.append(row)
    if type(rows) is not list or not 1 <= len(rows) <= MAX_SERVICES:
        _fail("compose_ps_invalid")
    return rows


def _finite_number(value):
    return (type(value) in (int, float)
            and (type(value) is not int or -(2**63) <= value <= 2**63-1)
            and math.isfinite(value))


def _now(clock):
    try:
        value = clock()
    except BaseException:
        _fail("clock_failed")
    if not _finite_number(value):
        _fail("clock_invalid")
    return float(value)


def _lock_configurations(parent: Path, identity: tuple[int, ...]) -> int | None:
    if os.name == "nt":
        # The real executor requires the Linux Docker socket. Windows runs the offline tests.
        return None
    fd = None
    try:
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) != identity[:2]:
            _fail("configuration_directory_changed")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, PrebuiltTargetError):
        if fd is not None:
            os.close(fd)
        _fail("configuration_lock_unavailable")
    return fd


def _write_private_file(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        stream = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        raise
    with stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _older_configurations(parent: Path, prefix: str) -> dict[Path, tuple[int, ...]]:
    older = {}
    for directory in parent.iterdir():
        suffix = directory.name.removeprefix(prefix)
        if suffix == directory.name or not re.fullmatch(r"[a-z0-9_]{8}", suffix):
            continue
        try:
            older[directory] = _identity(directory, kind="dir", required_mode=0o700)
        except PrebuiltTargetError:
            continue
    return older


def _discard_older_configurations(older: dict[Path, tuple[int, ...]], release_files: tuple[str, ...] = ()) -> None:
    for directory, identity in older.items():
        if _identity(directory, kind="dir", required_mode=0o700) != identity:
            _fail("cleanup_identity_changed")
        files = list(directory.iterdir())
        # An interrupted release-file render can leave that file beside the other two.
        if any(path.name not in {_DEPLOYED_COMPOSE, _RENDER_OVERRIDE, *release_files} for path in files):
            continue
        for path in files:
            _identity(path, kind="file", required_mode=0o600)
        for path in files:
            path.unlink()
        directory.rmdir()


def _render_checked(
    run: Callable, *, target: TargetSpec, app: Path, runtime: Path, directory: Path,
    snapshots: dict, files: tuple[str, ...], released: dict[str, str], sidecars: dict[str, str],
    temporary: tuple[Path, ...] = (),
) -> _Rendered:
    """Render `files` with the released images and hold the result to the expected service set."""
    override = directory / _RENDER_OVERRIDE
    # !reset removes a base build mapping; plain null would inherit it.
    override_data = ("services:\n" + "".join(
        f"  {service}:\n    image: {json.dumps(released[service])}\n    build: !reset null\n"
        f"    env_file: [{json.dumps(str(runtime))}]\n"
        for service in released)).encode("ascii")
    _write_private_file(override, override_data)
    snapshots[override] = _identity(override, kind="file")
    compose_base = (*_DOCKER, "compose", "--project-name", target.project_name,
                    "--project-directory", str(app))
    compose_prefix = list(compose_base)
    for filename in files:
        compose_prefix.extend(("--file", filename))
    compose_prefix.extend(("--file", str(override)))
    compose_prefix.extend(("--env-file", str(runtime)))
    config_raw = run(tuple(compose_prefix) + ("config", "--format", "json"), capture=True)
    config = _safe_json(config_raw)
    if type(config) is not dict or type(config.get("services")) is not dict:
        _fail("compose_config_invalid")
    service_config = config["services"]
    expected_services = set(released) | set(sidecars)
    if set(service_config) != expected_services:
        _fail("compose_services_mismatch")
    _validate_rendered_mounts(config, target)
    wanted_images = {**sidecars, **released}
    one_shot = frozenset(target.one_shot_services)
    health_required = set()
    for service, rendered in service_config.items():
        if type(rendered) is not dict or "build" in rendered:
            _fail("compose_build_rejected")
        if "env_file" in rendered:
            _fail("compose_configuration_not_reusable")
        wanted = wanted_images[service]
        if rendered.get("image") != wanted:
            _fail("compose_image_mismatch")
        if service in one_shot:
            # A one-shot helper must not restart by itself: it runs once, exits, and is judged by its exit code.
            deploy = rendered.get("deploy")
            restart_policy = deploy.get("restart_policy") if type(deploy) is dict else None
            condition = restart_policy.get("condition") if type(restart_policy) is dict else None
            if rendered.get("restart") not in (None, "no") or condition not in (None, "none"):
                _fail("one_shot_restart_invalid")
        healthcheck = rendered.get("healthcheck")
        if healthcheck is not None:
            if (type(healthcheck) is not dict or ("disable" in healthcheck
                    and type(healthcheck["disable"]) is not bool)):
                _fail("compose_healthcheck_invalid")
            if healthcheck.get("disable") is not True and healthcheck.get("test") != ["NONE"]:
                health_required.add(service)
    return _Rendered(config, config_raw, released, wanted_images, expected_services, health_required,
                     compose_base, (override, *temporary))


def _check_compose_policy(policy: object, target: TargetSpec) -> None:
    if policy is None:
        return
    release_compose.validate_policy(policy, PrebuiltTargetError, _SERVICE)
    # The release file replaces exactly one control and is written under its name.
    if len(target.compose) != 1 or target.compose[0].filename == _RENDER_OVERRIDE:
        _fail("compose_policy_invalid")


def _render_release(
    policy: object, *, runner: Callable, target: TargetSpec, app: Path, runtime: Path,
    temp_parent: Path, output_dir: Path, snapshots: dict, pinned_released: Callable[[], dict],
    pinned_sidecars: dict[str, str], release_images: Callable, pull_primary: bool, source_sha: str,
) -> tuple[_Rendered, str | None, str | None, str | None]:
    """(rendered, release file sha256, primary image, compose source); sha256 and image are None for pinned files."""
    scratch: Path | None = None

    def render_file(payload: bytes, released: dict, sidecars: dict) -> _Rendered:
        nonlocal scratch
        directory, current = output_dir, snapshots
        if not policy.enforce:
            # A shadow run renders apart, so the pinned deploy after it starts from an untouched state.
            scratch = Path(tempfile.mkdtemp(prefix=f"prebuilt-target-shadow-{target.project_name}-", dir=temp_parent))
            directory, current = scratch, dict(snapshots)
            current[scratch] = _identity(scratch, kind="dir", required_mode=0o700)
        control = directory / target.compose[0].filename
        _write_private_file(control, payload)
        current[control] = _identity(control, kind="file", required_mode=0o600)
        return _render_checked(runner(current), target=target, app=app, runtime=runtime, directory=directory,
                               snapshots=current, files=(str(control),), released=released, sidecars=sidecars,
                               temporary=(control,))

    if policy is not None:
        tools = release_compose.ReleaseTools(
            error=PrebuiltTargetError, run=runner(snapshots), docker=_DOCKER, safe_json=_safe_json,
            validate_control=_validate_compose_control, valid_image=_valid_pinned_image,
            service_pattern=_SERVICE, max_services=MAX_SERVICES)
        try:
            admitted = release_compose.admit_release(
                tools, policy, target=target, source_sha=source_sha, release_images=release_images,
                pull_primary=pull_primary, render=render_file)
        finally:
            if scratch is not None:
                shutil.rmtree(scratch, ignore_errors=True)
        if admitted is not None:
            return admitted.rendered, admitted.sha256, admitted.primary_image, "release"
    rendered = _render_checked(
        runner(snapshots), target=target, app=app, runtime=runtime, directory=output_dir, snapshots=snapshots,
        files=tuple(control.filename for control in target.compose), released=pinned_released(),
        sidecars=pinned_sidecars)
    return rendered, None, None, "approved" if policy is not None and policy.enforce else None


def execute_image_deployment(
    raw_manifest: bytes,
    *,
    expected_identity: release_manifest.ReleaseIdentity,
    expected_image_namespace: str,
    resolve_pushed_image: Callable[[str, str], Mapping[str, object]],
    target: TargetSpec,
    executor: _Executor | None = None,
    clock: Callable[[], float] = time.monotonic,
    deadline: float | None = None,
    recovery: object | None = None,
    compose_policy: release_compose.ComposePolicy | None = None,
) -> DeploymentResult:
    """Validate, pull and activate one immutable image using target Docker.

    The caller owns WM-SEC-17 authorization, source/artifact retrieval and the
    scoped runtime-env provider. This function runs only on the app target.
    """
    app, runtime, docker_config, temp_parent, sidecars = _validate_target(target, expected_identity)
    _check_compose_policy(compose_policy, target)
    if type(raw_manifest) is not bytes or len(raw_manifest) > 16384:
        _fail("manifest_bytes_required")
    if (type(expected_image_namespace) is not str or len(expected_image_namespace) > 256
            or not release_manifest._IMAGE_NAMESPACE.fullmatch(expected_image_namespace)):
        _fail("image_namespace_invalid")
    if not callable(resolve_pushed_image) or not callable(clock):
        _fail("executor_invalid")
    if executor is not None and not callable(getattr(executor, "run", None)):
        _fail("executor_invalid")
    start = _now(clock)
    if deadline is None:
        whole_deadline = float(start) + MAX_DEPLOY_SECONDS
    else:
        if not _finite_number(deadline) or deadline <= start:
            _fail("deadline_invalid")
        whole_deadline = min(float(deadline), float(start) + MAX_DEPLOY_SECONDS)
    # The further images of the release are named by this trusted target only (a manifest cannot add or drop one).
    additional_namespaces = {key: namespace for _, key, namespace in target.additional_image_services}
    if expected_image_namespace in additional_namespaces.values():
        _fail("additional_services_invalid")
    try:
        preflight = release_manifest.validate_manifest_structure(raw_manifest,
            expected=expected_identity, expected_image_namespace=expected_image_namespace,
            expected_additional_namespaces=additional_namespaces)
        if preflight["kind"] != "image":
            _fail("image_manifest_required")
    except release_manifest.ManifestError:
        _fail("manifest_invalid")
    if _now(clock) >= whole_deadline:
        _fail("deadline_exceeded")
    snapshots, _ = _private_inputs(target, app, runtime, docker_config, temp_parent)
    _check_snapshots(snapshots)
    def bounded_resolver(namespace, tag):
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        value = resolve_pushed_image(namespace, tag)
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        return value
    try:
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        manifest = release_manifest.validate_manifest(
            raw_manifest, expected=expected_identity,
            expected_image_namespace=expected_image_namespace,
            resolve_pushed_image=bounded_resolver,
            expected_additional_namespaces=additional_namespaces,
        )
    except release_manifest.ManifestError:
        _fail("manifest_invalid")
    except PrebuiltTargetError:
        raise
    except BaseException:
        _fail("manifest_validation_failed")
    try:
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
    except PrebuiltTargetError:
        raise
    except BaseException:
        _fail("clock_failed")
    if manifest.get("kind") != "image":
        _fail("image_manifest_required")
    image = manifest["output"]["image"]
    # service -> immutable image of this release, for every service that runs a released image
    released = {service: image for service in target.image_services}
    for service, key, _ in target.additional_image_services:
        released[service] = manifest["output"]["additional_images"][key]
    one_shot = frozenset(target.one_shot_services)
    if not _release_ref_allowed(target.environment, expected_identity.repository, expected_identity.ref):
        _fail("environment_ref_mismatch")
    output_dir: Path | None = None
    output_identity = None
    configuration_lock = None
    activation_attempted = False
    recovery_started = False
    failure: PrebuiltTargetError | None = None
    deployment_result: DeploymentResult | None = None
    try:
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        configuration_lock = _lock_configurations(temp_parent, snapshots[temp_parent])
        prefix = f"prebuilt-target-config-{target.project_name}-"
        older_configurations = _older_configurations(temp_parent, prefix)
        output_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=temp_parent))
        output_identity = _identity(output_dir, kind="dir", required_mode=0o700)
        snapshots[output_dir] = output_identity
        child_env = {"PATH": os.defpath, "HOME": str(Path.home()), "LANG": "C.UTF-8",
                     "LC_ALL": "C.UTF-8", "DOCKER_CONFIG": str(docker_config)}
        selected_executor = executor if executor is not None else _SubprocessExecutor()
        runner = lambda current: lambda args, capture=False: _run(
            selected_executor, args, cwd=str(app), env=child_env,
            timeout=whole_deadline - _now(clock), capture=capture,
            deadline=whole_deadline, clock=clock, snapshots=current,
        )
        run = runner(snapshots)
        images = {expected_image_namespace: image,
                  **{namespace: released[service] for service, _, namespace in target.additional_image_services}}
        rendered_release, compose_sha256, _, compose_source = _render_release(
            compose_policy, runner=runner, target=target, app=app, runtime=runtime, temp_parent=temp_parent,
            output_dir=output_dir, snapshots=snapshots, pinned_released=lambda: released,
            pinned_sidecars=dict(sidecars), release_images=lambda: (image, images), pull_primary=True,
            source_sha=expected_identity.sha)
        config, config_raw = rendered_release.config, rendered_release.config_raw
        expected_services, wanted_images = rendered_release.expected_services, rendered_release.wanted_images
        health_required, compose_base = rendered_release.health_required, rendered_release.compose_base

        # The canonical Compose model embeds the resolved environment. Recovery
        # receives only the label paths, so it must be able to reload this model
        # with no dependency on the provider's current runtime input.
        deployed_config = output_dir / _DEPLOYED_COMPOSE
        _write_private_file(deployed_config, config_raw)
        snapshots[deployed_config] = _identity(deployed_config, kind="file", required_mode=0o600)
        command_prefix = (*compose_base, "--file", str(deployed_config))
        child_env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        reloaded = run(command_prefix + ("config", "--format", "json"), capture=True)
        if _safe_json(reloaded) != config:
            _fail("compose_configuration_not_reusable")
        for temporary in rendered_release.temporary:
            temporary.unlink()
            del snapshots[temporary]
        if configuration_lock is not None:
            output_fd = os.open(output_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(output_fd)
                os.fsync(configuration_lock)
            finally:
                os.close(output_fd)

        recovery_admitted = _require_gate_state(
            target.project_name, recovery if target.environment == "staging" else None)
        run(command_prefix + ("pull",))
        _check_image_labels(config["services"], run, PrebuiltTargetError)

        def image_command(reference: str) -> tuple[list[str], list[str]]:
            raw_command = run(_DOCKER + ("image", "inspect", "--format", _IMAGE_COMMAND_TEMPLATE, reference), capture=True)
            command_text = raw_command.decode("utf-8", errors="strict")
            # The template ends in its own newline and Docker Engine 29 appends one more (measured on the staging host, 2026-11-15,
            # as for the container inspect below): exactly one extra newline is accepted.
            if command_text.endswith("\n\n"):
                command_text = command_text[:-1]
            lines = command_text.splitlines()
            if len(lines) != 2:
                _fail("gate_command_unavailable")
            return (_argv_list(_safe_json((lines[0] + "\n").encode("utf-8"))),
                    _argv_list(_safe_json((lines[1] + "\n").encode("utf-8"))))

        gated_config = _gated_configuration(config, target.project_name, image_command)
        if gated_config != config:
            replacement = output_dir / (_DEPLOYED_COMPOSE + ".gated")
            _write_private_file(replacement, json.dumps(gated_config, separators=(",", ":")).encode("utf-8"))
            os.replace(replacement, deployed_config)
            if configuration_lock is not None:
                output_fd = os.open(output_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(output_fd)
                finally:
                    os.close(output_fd)
            snapshots[deployed_config] = _identity(deployed_config, kind="file", required_mode=0o600)
            reloaded = run(command_prefix + ("config", "--format", "json"), capture=True)
            if _safe_json(reloaded) != gated_config:
                _fail("compose_configuration_not_reusable")
        # A failed or interrupted up can already have created some containers.
        # Keep both generations until a later complete deployment replaces them.
        if recovery_admitted:
            recovery_started = True
            recovery.before_activate()
        activation_attempted = True
        try:
            run(command_prefix + ("up", "--detach", "--no-build", "--pull", "never",
                                  "--force-recreate", "--remove-orphans"))
        except PrebuiltTargetError as exc:
            # A helper that exits non-zero makes `up` fail on its dependants: name it instead of the bare command failure.
            if one_shot and exc.code == "command_failed":
                try:
                    named = _named_one_shot_failure(
                        run(command_prefix + ("ps", "--all", "--format", "json", "--no-trunc"), capture=True),
                        expected_services, target.project_name, one_shot)
                except BaseException:
                    named = None
                if named is not None:
                    _fail(named)
            raise
        migrated = target.migrate_service is not None
        if migrated:
            run(command_prefix + ("exec", "-T", target.migrate_service, "python", "manage.py",
                                  "migrate", "--noinput"))
        health_started = _now(clock)
        while True:
            ps_raw = run(command_prefix + ("ps", "--all", "--format", "json", "--no-trunc"), capture=True)
            try:
                observed = _decode_ps(ps_raw, expected_services, target.project_name, one_shot)
                break
            except PrebuiltTargetError as exc:
                if exc.code != "compose_ps_health_pending":
                    raise
                if _now(clock) + HEALTH_POLL_SECONDS >= min(whole_deadline, health_started + HEALTH_WAIT_SECONDS):
                    _fail("health_wait_timeout")
            _pause(HEALTH_POLL_SECONDS)
        for service in sorted(expected_services):
            cid, _, _ = observed[service]
            inspect_raw = _run(
                selected_executor,
                _DOCKER + ("inspect", "--format", _INSPECT_TEMPLATE, cid),
                cwd=str(app), env=child_env,
                timeout=min(MAX_COMMAND_SECONDS, whole_deadline - _now(clock)), capture=True,
                deadline=whole_deadline, clock=clock, snapshots=snapshots,
            )
            inspect_text = inspect_raw.decode("utf-8", errors="strict")
            # The template ends in its own newline and Docker Engine 29 appends one more, so real output ends in "\n\n"
            # (pilot step 8: 9 items, container_inspect_invalid on every real deployment). Exactly one extra newline is
            # accepted; any further empty line or a missing field still fails the count below.
            if inspect_text.endswith("\n\n"):
                inspect_text = inspect_text[:-1]
            fields = inspect_text.splitlines()
            if len(fields) != 8:
                _fail("container_inspect_invalid")
            values = [_safe_json((field + "\n").encode("utf-8")) for field in fields]
            (actual_image, state, restarting, health, actual_project, actual_service,
             working_directory, configuration_files) = values
            wanted = wanted_images[service]
            if actual_image != wanted or actual_project != target.project_name or actual_service != service:
                _fail("container_identity_mismatch")
            if working_directory != str(app) or configuration_files != str(deployed_config):
                _fail("container_configuration_mismatch")
            if service in one_shot:
                # Already judged by its exit code in _decode_ps; here it must still be stopped and not restarting.
                if state != "exited" or restarting is not False:
                    _fail(_one_shot_code("running", service))
                continue
            if (state != "running" or restarting is not False or health not in (None, "healthy")
                    or (service in health_required and health != "healthy")):
                _fail("container_unhealthy")
        # Compose ps can omit project containers without a Compose config hash.
        # Verify the complete Engine inventory before deleting any older model.
        project_ids = run(_DOCKER + (
            "ps", "--all", "--quiet", "--no-trunc",
            "--filter", f"label=com.docker.compose.project={target.project_name}",
        ), capture=True)
        if sorted(project_ids.splitlines()) != sorted(cid.encode("ascii") for cid, _, _ in observed.values()):
            _fail("container_inventory_mismatch")
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        if recovery_admitted:
            try:
                recovery.verified({
                    "project_name": target.project_name,
                    "source_repository": expected_identity.repository,
                    "source_sha": expected_identity.sha,
                    "run_id": expected_identity.run_id,
                    "attempt": expected_identity.attempt,
                    "image_digest": image.rsplit("@", 1)[1],
                    "services": sorted(expected_services),
                    "one_shot_services": sorted(one_shot),
                })
            except BaseException:
                _fail("recovery_completion_failed")
        _discard_older_configurations(older_configurations, tuple(item.filename for item in target.compose))
        deployment_result = DeploymentResult(
            image=image, project_name=target.project_name, environment=target.environment,
            source_repository=expected_identity.repository, source_sha=expected_identity.sha,
            run_id=expected_identity.run_id, attempt=expected_identity.attempt,
            services=tuple(sorted(expected_services)), migrated=migrated, compose_sha256=compose_sha256,
            compose_source=compose_source,
        )
    except PrebuiltTargetError as exc:
        failure = exc
    except BaseException:
        failure = PrebuiltTargetError("execution_failed")
    finally:
        try:
            if output_dir is not None and not activation_attempted:
                _check_snapshots({temp_parent: snapshots[temp_parent]})
                if output_identity is None:
                    # No payload exists before identity validation. Only remove
                    # the newly allocated empty directory, never recurse here.
                    os.rmdir(output_dir)
                else:
                    current = _identity(output_dir, kind="dir")
                    if current != output_identity:
                        _fail("cleanup_identity_changed")
                    shutil.rmtree(output_dir)
        except PrebuiltTargetError as exc:
            if failure is None or not recovery_started:
                failure = exc
        except BaseException:
            if failure is None or not recovery_started:
                failure = PrebuiltTargetError("cleanup_failed")
        finally:
            if configuration_lock is not None:
                if not recovery_started:
                    os.close(configuration_lock)
                else:
                    try:
                        os.close(configuration_lock)
                    except BaseException:
                        if failure is None:
                            failure = PrebuiltTargetError("cleanup_failed")
    if failure is not None:
        if recovery_started:
            try:
                recovery.failed()
            except BaseException:
                pass
        raise PrebuiltTargetError(failure.code) from None
    if deployment_result is None:
        _fail("execution_failed")
    return deployment_result



def execute_image_recreate(
    *, expected_identity: release_manifest.ReleaseIdentity, released_images: dict,
    target: TargetSpec, executor: _Executor | None = None,
    clock: Callable[[], float] = time.monotonic, deadline: float | None = None,
    recovery: object | None = None,
    compose_policy: release_compose.ComposePolicy | None = None,
) -> DeploymentResult:
    """Recreate a target at its supplied immutable release images."""
    if type(released_images) is not dict:
        _fail("recreate_images_invalid")
    # An enforced release file names its own services; the record only supplies the digest per image namespace.
    from_file = getattr(compose_policy, "enforce", None) is True
    try:
        expected_released = set(target.image_services) | {s for s, _, _ in target.additional_image_services}
        names_valid = (bool(released_images) and all(_plain_text(name, _SERVICE) for name in released_images)
                       if from_file else set(released_images) == expected_released)
        valid_images = (names_valid and all(
            _valid_pinned_image(value) and "@sha256:" in value for value in released_images.values()))
    except (AttributeError, TypeError, ValueError):
        _fail("recreate_images_invalid")
    if not valid_images:
        _fail("recreate_images_invalid")
    app, runtime, docker_config, temp_parent, sidecars = _validate_target(target, expected_identity)
    _check_compose_policy(compose_policy, target)
    if not callable(clock):
        _fail("executor_invalid")
    if executor is not None and not callable(getattr(executor, "run", None)):
        _fail("executor_invalid")
    start = _now(clock)
    if deadline is None:
        whole_deadline = float(start) + MAX_DEPLOY_SECONDS
    else:
        if not _finite_number(deadline) or deadline <= start:
            _fail("deadline_invalid")
        whole_deadline = min(float(deadline), float(start) + MAX_DEPLOY_SECONDS)
    if _now(clock) >= whole_deadline:
        _fail("deadline_exceeded")
    snapshots, _ = _private_inputs(target, app, runtime, docker_config, temp_parent)
    _check_snapshots(snapshots)
    released_images = dict(released_images)
    one_shot = frozenset(target.one_shot_services)
    if not _release_ref_allowed(target.environment, expected_identity.repository, expected_identity.ref):
        _fail("environment_ref_mismatch")
    output_dir: Path | None = None
    output_identity = None
    configuration_lock = None
    activation_attempted = False
    recovery_started = False
    failure: PrebuiltTargetError | None = None
    deployment_result: DeploymentResult | None = None
    try:
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        configuration_lock = _lock_configurations(temp_parent, snapshots[temp_parent])
        prefix = f"prebuilt-target-config-{target.project_name}-"
        older_configurations = _older_configurations(temp_parent, prefix)
        output_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=temp_parent))
        output_identity = _identity(output_dir, kind="dir", required_mode=0o700)
        snapshots[output_dir] = output_identity
        child_env = {"PATH": os.defpath, "HOME": str(Path.home()), "LANG": "C.UTF-8",
                     "LC_ALL": "C.UTF-8", "DOCKER_CONFIG": str(docker_config)}
        selected_executor = executor if executor is not None else _SubprocessExecutor()
        runner = lambda current: lambda args, capture=False: _run(
            selected_executor, args, cwd=str(app), env=child_env,
            timeout=whole_deadline - _now(clock), capture=capture,
            deadline=whole_deadline, clock=clock, snapshots=current,
        )
        run = runner(snapshots)

        def pinned_released() -> dict:
            names = (*target.image_services, *(item[0] for item in target.additional_image_services))
            if set(released_images) != set(names):
                _fail("recreate_images_invalid")
            return {service: released_images[service] for service in names}

        additional_namespaces = {namespace for _, _, namespace in target.additional_image_services}
        rendered_release, compose_sha256, primary_image, compose_source = _render_release(
            compose_policy, runner=runner, target=target, app=app, runtime=runtime, temp_parent=temp_parent,
            output_dir=output_dir, snapshots=snapshots, pinned_released=pinned_released,
            pinned_sidecars=dict(sidecars),
            release_images=lambda: release_compose.images_by_namespace(
                released_images, additional_namespaces, PrebuiltTargetError),
            pull_primary=False, source_sha=expected_identity.sha)
        config, config_raw = rendered_release.config, rendered_release.config_raw
        released = rendered_release.released
        expected_services, wanted_images = rendered_release.expected_services, rendered_release.wanted_images
        health_required, compose_base = rendered_release.health_required, rendered_release.compose_base
        sidecar_names = expected_services - set(released)
        image = primary_image if primary_image is not None else released[target.image_services[0]]

        # The canonical Compose model embeds the resolved environment. Recovery
        # receives only the label paths, so it must be able to reload this model
        # with no dependency on the provider's current runtime input.
        deployed_config = output_dir / _DEPLOYED_COMPOSE
        _write_private_file(deployed_config, config_raw)
        snapshots[deployed_config] = _identity(deployed_config, kind="file", required_mode=0o600)
        command_prefix = (*compose_base, "--file", str(deployed_config))
        child_env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        reloaded = run(command_prefix + ("config", "--format", "json"), capture=True)
        if _safe_json(reloaded) != config:
            _fail("compose_configuration_not_reusable")
        for temporary in rendered_release.temporary:
            temporary.unlink()
            del snapshots[temporary]
        if configuration_lock is not None:
            output_fd = os.open(output_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(output_fd)
                os.fsync(configuration_lock)
            finally:
                os.close(output_fd)

        recovery_admitted = _require_gate_state(
            target.project_name, recovery if target.environment == "staging" else None)
        run(command_prefix + ("pull",))
        _check_image_labels(config["services"], run, PrebuiltTargetError)

        def image_command(reference: str) -> tuple[list[str], list[str]]:
            raw_command = run(_DOCKER + ("image", "inspect", "--format", _IMAGE_COMMAND_TEMPLATE, reference), capture=True)
            command_text = raw_command.decode("utf-8", errors="strict")
            # The template ends in its own newline and Docker Engine 29 appends one more (measured on the staging host, 2026-11-15,
            # as for the container inspect below): exactly one extra newline is accepted.
            if command_text.endswith("\n\n"):
                command_text = command_text[:-1]
            lines = command_text.splitlines()
            if len(lines) != 2:
                _fail("gate_command_unavailable")
            return (_argv_list(_safe_json((lines[0] + "\n").encode("utf-8"))),
                    _argv_list(_safe_json((lines[1] + "\n").encode("utf-8"))))

        gated_config = _gated_configuration(config, target.project_name, image_command)
        if gated_config != config:
            replacement = output_dir / (_DEPLOYED_COMPOSE + ".gated")
            _write_private_file(replacement, json.dumps(gated_config, separators=(",", ":")).encode("utf-8"))
            os.replace(replacement, deployed_config)
            if configuration_lock is not None:
                output_fd = os.open(output_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(output_fd)
                finally:
                    os.close(output_fd)
            snapshots[deployed_config] = _identity(deployed_config, kind="file", required_mode=0o600)
            reloaded = run(command_prefix + ("config", "--format", "json"), capture=True)
            if _safe_json(reloaded) != gated_config:
                _fail("compose_configuration_not_reusable")
        # A failed or interrupted up can already have created some containers.
        # Keep both generations until a later complete deployment replaces them.
        if recovery_admitted:
            recovery_started = True
            recovery.before_activate()
        activation_attempted = True
        # --no-deps skips the dependency wait a plain up would do, so the sidecars (the dependencies) are waited for here.
        for names, wait in ((sorted(sidecar_names - one_shot), ("--wait",)), (sorted(set(released) - one_shot), ())):
            if names:
                run(command_prefix + ("up", "--detach", *wait, "--no-build", "--pull", "never",
                                      "--force-recreate", "--no-deps", *names))
        migrated = False
        health_started = _now(clock)
        while True:
            ps_raw = run(command_prefix + ("ps", "--all", "--format", "json", "--no-trunc"), capture=True)
            try:
                observed = _decode_ps(ps_raw, expected_services, target.project_name, one_shot)
                break
            except PrebuiltTargetError as exc:
                if exc.code != "compose_ps_health_pending":
                    raise
                if _now(clock) + HEALTH_POLL_SECONDS >= min(whole_deadline, health_started + HEALTH_WAIT_SECONDS):
                    _fail("health_wait_timeout")
            _pause(HEALTH_POLL_SECONDS)
        for service in sorted(expected_services):
            cid, _, _ = observed[service]
            inspect_raw = _run(
                selected_executor,
                _DOCKER + ("inspect", "--format", _INSPECT_TEMPLATE, cid),
                cwd=str(app), env=child_env,
                timeout=min(MAX_COMMAND_SECONDS, whole_deadline - _now(clock)), capture=True,
                deadline=whole_deadline, clock=clock, snapshots=snapshots,
            )
            inspect_text = inspect_raw.decode("utf-8", errors="strict")
            # The template ends in its own newline and Docker Engine 29 appends one more, so real output ends in "\n\n"
            # (pilot step 8: 9 items, container_inspect_invalid on every real deployment). Exactly one extra newline is
            # accepted; any further empty line or a missing field still fails the count below.
            if inspect_text.endswith("\n\n"):
                inspect_text = inspect_text[:-1]
            fields = inspect_text.splitlines()
            if len(fields) != 8:
                _fail("container_inspect_invalid")
            values = [_safe_json((field + "\n").encode("utf-8")) for field in fields]
            (actual_image, state, restarting, health, actual_project, actual_service,
             working_directory, configuration_files) = values
            wanted = wanted_images[service]
            if actual_image != wanted or actual_project != target.project_name or actual_service != service:
                _fail("container_identity_mismatch")
            # A recreate does not run the one-shot services again: their containers keep the configuration label of the
            # deployment that ran them, so only the long-running services are held to the new configuration file.
            if working_directory != str(app) or (service not in one_shot and configuration_files != str(deployed_config)):
                _fail("container_configuration_mismatch")
            if service in one_shot:
                # Already judged by its exit code in _decode_ps; here it must still be stopped and not restarting.
                if state != "exited" or restarting is not False:
                    _fail(_one_shot_code("running", service))
                continue
            if (state != "running" or restarting is not False or health not in (None, "healthy")
                    or (service in health_required and health != "healthy")):
                _fail("container_unhealthy")
        # Compose ps can omit project containers without a Compose config hash.
        # Verify the complete Engine inventory before deleting any older model.
        project_ids = run(_DOCKER + (
            "ps", "--all", "--quiet", "--no-trunc",
            "--filter", f"label=com.docker.compose.project={target.project_name}",
        ), capture=True)
        if sorted(project_ids.splitlines()) != sorted(cid.encode("ascii") for cid, _, _ in observed.values()):
            _fail("container_inventory_mismatch")
        if _now(clock) >= whole_deadline:
            _fail("deadline_exceeded")
        if recovery_admitted:
            try:
                recovery.verified({
                    "project_name": target.project_name,
                    "source_repository": expected_identity.repository,
                    "source_sha": expected_identity.sha,
                    "run_id": expected_identity.run_id,
                    "attempt": expected_identity.attempt,
                    "image_digest": image.rsplit("@", 1)[1],
                    "services": sorted(expected_services),
                    "one_shot_services": sorted(one_shot),
                })
            except BaseException:
                _fail("recovery_completion_failed")
        # One-shot containers are not recreated and keep the configuration label of the deployment that ran them, which
        # recovery reloads: with one-shot services the older generations stay until a later complete deployment replaces them.
        if not one_shot:
            _discard_older_configurations(older_configurations, tuple(item.filename for item in target.compose))
        deployment_result = DeploymentResult(
            image=image, project_name=target.project_name, environment=target.environment,
            source_repository=expected_identity.repository, source_sha=expected_identity.sha,
            run_id=expected_identity.run_id, attempt=expected_identity.attempt,
            services=tuple(sorted(expected_services)), migrated=migrated, compose_sha256=compose_sha256,
            compose_source=compose_source,
        )
    except PrebuiltTargetError as exc:
        failure = exc
    except BaseException:
        failure = PrebuiltTargetError("execution_failed")
    finally:
        try:
            if output_dir is not None and not activation_attempted:
                _check_snapshots({temp_parent: snapshots[temp_parent]})
                if output_identity is None:
                    # No payload exists before identity validation. Only remove
                    # the newly allocated empty directory, never recurse here.
                    os.rmdir(output_dir)
                else:
                    current = _identity(output_dir, kind="dir")
                    if current != output_identity:
                        _fail("cleanup_identity_changed")
                    shutil.rmtree(output_dir)
        except PrebuiltTargetError as exc:
            if failure is None or not recovery_started:
                failure = exc
        except BaseException:
            if failure is None or not recovery_started:
                failure = PrebuiltTargetError("cleanup_failed")
        finally:
            if configuration_lock is not None:
                if not recovery_started:
                    os.close(configuration_lock)
                else:
                    try:
                        os.close(configuration_lock)
                    except BaseException:
                        if failure is None:
                            failure = PrebuiltTargetError("cleanup_failed")
    if failure is not None:
        if recovery_started:
            try:
                recovery.failed()
            except BaseException:
                pass
        raise PrebuiltTargetError(failure.code) from None
    if deployment_result is None:
        _fail("execution_failed")
    return deployment_result


def _run(executor: _Executor, argv: tuple[str, ...], *, cwd: str, env: Mapping[str, str],
         timeout: float, capture: bool, deadline: float, clock: Callable[[], float],
         snapshots: Mapping[Path, tuple[int, int, int, int, int, int]]) -> bytes:
    now = _now(clock)
    if now >= deadline:
        _fail("deadline_exceeded")
    _check_snapshots(snapshots)
    try:
        result = executor.run(argv, cwd=cwd, env=env, timeout=min(MAX_COMMAND_SECONDS, timeout), capture=capture)
    except PrebuiltTargetError:
        raise
    except BaseException:
        _fail("command_failed")
    after = _now(clock)
    if after >= deadline:
        _fail("deadline_exceeded")
    _check_snapshots(snapshots)
    if type(result) is not _CommandResult or type(result.returncode) is not int or result.returncode != 0:
        _fail("command_failed")
    if type(result.stdout) is not bytes or len(result.stdout) > MAX_METADATA_BYTES:
        _fail("command_metadata_invalid")
    if not capture and result.stdout:
        _fail("command_metadata_invalid")
    return result.stdout
