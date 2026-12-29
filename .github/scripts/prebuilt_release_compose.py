"""The compose file an image release carries, and its admission on the target.

The primary image of a release holds the compose file of its environment, its
hash, the environment and the source commit as four labels. This module extracts it, derives the services from it, applies the fixed
bans and proves foreign image versions. It has no import-time side effects and
no dependency on the executor: the caller supplies the Docker runner, the strict
readers and its error type through ``ReleaseTools``.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import re
from typing import Callable


LABEL_PAYLOAD = "io.bigler.webapps.compose"
LABEL_SHA256 = "io.bigler.webapps.compose.sha256"
LABEL_ENVIRONMENT = "io.bigler.webapps.compose.environment"
LABEL_SOURCE = "io.bigler.webapps.compose.source"
_LABELS = (LABEL_PAYLOAD, LABEL_SHA256, LABEL_ENVIRONMENT, LABEL_SOURCE)
MAX_RELEASE_COMPOSE_BYTES = 65536
_MAX_PAYLOAD_CHARS = 4 * ((MAX_RELEASE_COMPOSE_BYTES + 2) // 3)
_CONFIG_TEMPLATE = "{{json .Config}}"
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ADMISSION_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}\Z")
_PUBLISHED = re.compile(r"[0-9A-Fa-f.:]{0,64}:[0-9]{1,5}(?:-[0-9]{1,5})?:[0-9]{1,5}/(?:tcp|udp|sctp)\Z")
_NETWORK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_VERSION = re.compile(r"v?([0-9]+(?:\.[0-9]+)*)")
_PRE_RELEASE = ("rc", "alpha", "beta", "preview", "snapshot", "nightly", "pre", "dev",
                "unstable", "experimental", "canary", "milestone")
_EMPTY_LIST_KEYS = ("cap_add", "devices", "device_cgroup_rules", "volumes_from", "post_start", "pre_stop", "gpus")
_EMPTY_TEXT_KEYS = ("cgroup_parent", "userns_mode", "runtime")
_NAMESPACE_MODE_KEYS = ("network_mode", "pid", "ipc", "uts", "cgroup")
# Failures that leave an image unreadable; a timeout, a deadline or a replaced path is not one of them.
_UNREADABLE = frozenset({"command_failed", "command_metadata_invalid",
                         "command_metadata_too_large", "command_metadata_duplicate"})
# Codes an enforced release file failure keeps: the compose codes and the failures of the environment.
# Every other failure after the file was read is the file's own and becomes compose_release_invalid.
_KEPT = frozenset({
    "compose_approval_required", "compose_banned_setting", "compose_judge_failed", "compose_release_invalid",
    "deadline_exceeded", "command_timeout", "command_reader_busy", "command_invalid", "clock_failed",
    "clock_invalid", "compose_parser_unavailable", "compose_policy_invalid", "target_path_missing",
    "target_path_replaced", "target_symlink_rejected", "target_directory_invalid", "target_file_invalid",
    "target_owner_invalid", "target_mode_invalid",
})


@dataclass(frozen=True)
class ComposeAdmission:
    """One approved anchor under which the file may run."""

    label: str
    # (reviewed_ref, released_ref) digest-pinned references whose versions still have to be proven
    foreign: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ComposePolicy:
    """Trusted launcher policy. ``required_sha256`` selects recorded mode."""

    enforce: bool
    judge: Callable[[bytes], tuple[ComposeAdmission, ...]] | None
    report: Callable[[str, str | None, tuple[str, ...]], None]
    required_sha256: str | None = None
    published_ports: tuple[tuple[str, str], ...] = ()
    external_networks: tuple[str, ...] = ()
    # Set once a release with a file has succeeded for the target: an image without one is then refused.
    require_release_file: bool = False


@dataclass(frozen=True)
class ReleaseTools:
    """Capabilities of the executor. ``error(code)`` builds its failure type."""

    error: type
    run: Callable
    docker: tuple[str, ...]
    safe_json: Callable
    validate_control: Callable
    valid_image: Callable
    service_pattern: re.Pattern
    max_services: int


@dataclass(frozen=True)
class AdmittedRelease:
    sha256: str
    primary_image: str
    rendered: object


def _matches(value: object, pattern: re.Pattern) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def validate_policy(policy: object, error: type, service_pattern: re.Pattern) -> None:
    valid = (type(policy) is ComposePolicy and type(policy.enforce) is bool and callable(policy.report)
             and (policy.judge is None or callable(policy.judge))
             and (policy.required_sha256 is None or _matches(policy.required_sha256, _HASH))
             # Deploy mode needs a judge; a shadow run exists in deploy mode only.
             and (policy.required_sha256 is not None or policy.judge is not None)
             and (policy.enforce or policy.required_sha256 is None)
             and type(policy.require_release_file) is bool
             and type(policy.published_ports) is tuple and type(policy.external_networks) is tuple
             and all(type(item) is tuple and len(item) == 2 and _matches(item[0], service_pattern)
                     and _matches(item[1], _PUBLISHED) for item in policy.published_ports)
             and all(_matches(name, _NETWORK) for name in policy.external_networks))
    if not valid:
        raise error("compose_policy_invalid")


def images_by_namespace(released_images: dict, additional: set[str], error: type) -> tuple[str, dict[str, str]]:
    """The primary image and `namespace -> image` of a recorded release (recreate)."""
    images: dict[str, str] = {}
    for value in released_images.values():
        if images.setdefault(value.partition("@")[0], value) != value:
            raise error("recreate_images_invalid")
    primaries = [value for namespace, value in images.items() if namespace not in additional]
    if len(primaries) != 1:
        raise error("recreate_images_invalid")
    return primaries[0], images


def _image_config(tools: ReleaseTools, image: str) -> object:
    raw = tools.run((*tools.docker, "image", "inspect", "--format", _CONFIG_TEMPLATE, image), capture=True)
    # Docker Engine 29 appends one newline to the template's own; exactly one extra is accepted.
    if raw.endswith(b"\n\n"):
        raw = raw[:-1]
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise tools.error("command_metadata_invalid")
    return tools.safe_json(raw)


def extract_release_file(config: object, environment: str, source_sha: str, error: type) -> bytes | None:
    """The file bytes from the image's `.Config`, or None when all compose labels are absent.

    A present label needs the complete set, built for this environment and source commit.
    """
    labels = config.get("Labels") if type(config) is dict else False
    if labels is None:
        return None
    if type(config) is not dict or type(labels) is not dict:
        raise error("compose_release_invalid")
    if not any(key in labels for key in _LABELS):
        return None
    payload, digest, built_for, built_from = (labels.get(key) for key in _LABELS)
    if (type(payload) is not str or type(digest) is not str or not payload or len(payload) > _MAX_PAYLOAD_CHARS
            or built_for != environment or built_from != source_sha):
        raise error("compose_release_invalid")
    try:
        data = base64.b64decode(payload.encode("ascii"), validate=True)
    except ValueError:
        raise error("compose_release_invalid") from None
    if (base64.b64encode(data).decode("ascii") != payload or len(data) > MAX_RELEASE_COMPOSE_BYTES
            or hashlib.sha256(data).hexdigest() != digest):
        raise error("compose_release_invalid")
    return data


def derive_services(tools: ReleaseTools, payload: bytes, target: object, primary_image: str,
                    images: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """(released, sidecars) of a file that already passed the control validation."""
    import yaml
    try:
        root = yaml.safe_load(payload.decode("utf-8"))
    except Exception:
        raise tools.error("compose_control_invalid") from None
    services = root.get("services") if type(root) is dict else None
    if type(services) is not dict or not 1 <= len(services) <= tools.max_services:
        raise tools.error("compose_services_mismatch")
    primary = primary_image.partition("@")[0]
    own = {primary, *(namespace for _, _, namespace in target.additional_image_services)}
    released: dict[str, str] = {}
    sidecars: dict[str, str] = {}
    primary_services = set()
    for name, body in services.items():
        if not _matches(name, tools.service_pattern):
            raise tools.error("compose_services_mismatch")
        image = body.get("image") if type(body) is dict else None
        if type(image) is not str:
            raise tools.error("compose_image_mismatch")
        if image in own:
            if image not in images:
                failure = tools.error("compose_image_mismatch")
                failure.missing_record = True
                raise failure
            released[name] = images[image]
            if image == primary:
                primary_services.add(name)
        elif tools.valid_image(image):
            sidecars[name] = image
        else:
            raise tools.error("compose_image_mismatch")
    if (not primary_services
            or (target.migrate_service is not None and target.migrate_service not in primary_services)
            or any(name not in services for name in target.one_shot_services)):
        raise tools.error("compose_services_mismatch")
    return released, sidecars


def _port_allowed(service: str, port: object, allowed: tuple[tuple[str, str], ...]) -> bool:
    if type(port) is not dict or port.get("mode", "ingress") != "ingress":
        return False
    host_ip, published = port.get("host_ip", ""), port.get("published", "")
    target, protocol = port.get("target"), port.get("protocol", "tcp")
    if any(type(item) is not str for item in (host_ip, published, protocol)) or type(target) is not int:
        return False
    return (service, f"{host_ip}:{published}:{target}/{protocol}") in allowed


def _reserves_devices(body: dict) -> bool:
    value: object = body
    for key in ("deploy", "resources", "reservations"):
        value = value.get(key, {})
        if type(value) is not dict:
            return True
    return value.get("devices", []) != []


def _service_banned(name: str, body: dict, policy: ComposePolicy) -> bool:
    if _reserves_devices(body):
        return True
    if "privileged" in body and body["privileged"] is not False:
        return True
    if any(key in body and body[key] != [] for key in _EMPTY_LIST_KEYS):
        return True
    if any(key in body and body[key] != "" for key in _EMPTY_TEXT_KEYS):
        return True
    options = body.get("security_opt", [])
    if type(options) is not list or any(item != "no-new-privileges:true" for item in options):
        return True
    for key in _NAMESPACE_MODE_KEYS:
        value = body.get(key, "")
        if type(value) is not str or value == "host" or value.startswith("container:"):
            return True
    ports = body.get("ports", [])
    return type(ports) is not list or not all(_port_allowed(name, port, policy.published_ports) for port in ports)


def check_bans(config: dict, policy: ComposePolicy, error: type) -> None:
    """Fixed bans on the rendered configuration, independent of any approval."""
    if any(type(body) is not dict or _service_banned(name, body, policy)
           for name, body in config["services"].items()):
        raise error("compose_banned_setting")
    networks = config.get("networks", {})
    if type(networks) is not dict:
        raise error("compose_banned_setting")
    for network in networks.values():
        external = network.get("external", False) if type(network) is dict else None
        if type(external) is not bool or (external and (type(network.get("name")) is not str
                                                       or network["name"] not in policy.external_networks)):
            raise error("compose_banned_setting")


def _image_facts(config: object) -> tuple[dict, dict] | None:
    if type(config) is not dict:
        return None
    entries, labels = config.get("Env") or [], config.get("Labels") or {}
    if type(entries) is not list or type(labels) is not dict:
        return None
    env: dict[str, str] = {}
    for entry in entries:
        if type(entry) is not str:
            return None
        key, separator, value = entry.partition("=")
        if not separator or key in env:
            return None
        env[key] = value
    return env, labels


def _version(value: object) -> tuple[int, ...] | None:
    if type(value) is not str or len(value) > 128:
        return None
    match = _VERSION.match(value)
    if not match:
        return None
    # A pre-release has no defined order against its release, so it proves nothing. "~" sorts before
    # the release in Debian versions; the words also count as the start of a longer one ("prerelease").
    suffix = value[match.end():].lower()
    if "~" in suffix or any(word.startswith(_PRE_RELEASE) for word in re.findall(r"[a-z]+", suffix)):
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _not_lower(old: tuple[int, ...], new: tuple[int, ...]) -> bool:
    width = max(len(old), len(new))
    return old[0] == new[0] and new + (0,) * (width - len(new)) >= old + (0,) * (width - len(old))


def version_proven(reviewed: object, released: object) -> bool:
    """Both `.Config` objects prove the same major and a version that is not older."""
    old, new = _image_facts(reviewed), _image_facts(released)
    if old is None or new is None:
        return False
    (old_env, old_labels), (new_env, new_labels) = old, new
    if any(key in env for env in (old_env, new_env) for key in ("PG_MAJOR", "PG_VERSION")):
        majors = [_version(env.get("PG_MAJOR")) for env in (old_env, new_env)]
        versions = [_version(env.get("PG_VERSION")) for env in (old_env, new_env)]
        if None in majors or None in versions or majors[0] != majors[1]:
            return False
        if any(version[:len(major)] != major for major, version in zip(majors, versions)):
            return False
        return _not_lower(*versions)
    keys = [key for key in ("REDIS_VERSION", "CADDY_VERSION") if key in old_env or key in new_env]
    if keys:
        pairs = [(_version(old_env.get(key)), _version(new_env.get(key))) for key in keys]
    else:
        label = "org.opencontainers.image.version"
        pairs = [(_version(old_labels.get(label)), _version(new_labels.get(label)))]
    return all(None not in pair and _not_lower(*pair) for pair in pairs)


def _judge(tools: ReleaseTools, policy: ComposePolicy, payload: bytes) -> tuple[ComposeAdmission, ...]:
    try:
        admissions = policy.judge(payload)
    except tools.error:
        raise
    except Exception:
        raise tools.error("compose_judge_failed") from None
    if type(admissions) is not tuple or not admissions or not all(
            type(item) is ComposeAdmission and _matches(item.label, _ADMISSION_LABEL) and type(item.foreign) is tuple
            and all(type(pair) is tuple and len(pair) == 2 and all(tools.valid_image(ref) for ref in pair)
                    for pair in item.foreign)
            for item in admissions):
        raise tools.error("compose_approval_required")
    return admissions


def _proven_labels(tools: ReleaseTools, admissions: tuple[ComposeAdmission, ...]) -> tuple[str, ...]:
    configs: dict[str, object] = {}

    def config(reference: str) -> object:
        if reference not in configs:
            try:
                tools.run((*tools.docker, "pull", reference))
                configs[reference] = _image_config(tools, reference)
            except tools.error as exc:
                if exc.code not in _UNREADABLE:
                    raise
                configs[reference] = None
        return configs[reference]

    labels = tuple(item.label for item in admissions if all(
        old.partition("@")[0] == new.partition("@")[0] and version_proven(config(old), config(new))
        for old, new in item.foreign))
    if not labels:
        raise tools.error("compose_approval_required")
    return labels


def admit_release(tools: ReleaseTools, policy: ComposePolicy, *, target: object, source_sha: str,
                  release_images: Callable[[], tuple[str, dict[str, str]]], pull_primary: bool,
                  render: Callable[[bytes, dict, dict], object]) -> AdmittedRelease | None:
    """Run the policy once and report exactly once.

    Returns the admitted release, or None when the caller has to deploy its pinned
    files: the image carries no file, or the policy only records (shadow).
    """
    sha256 = None
    labels: tuple[str, ...] = ()
    result = None
    try:
        primary_image, images = release_images()
        if pull_primary:
            tools.run((*tools.docker, "pull", primary_image))
        payload = extract_release_file(
            _image_config(tools, primary_image), target.environment, source_sha, tools.error)
        if payload is None:
            if policy.required_sha256 is not None or policy.require_release_file:
                raise tools.error("compose_release_invalid")
            code = "no_release_file"
        else:
            sha256 = hashlib.sha256(payload).hexdigest()
            tools.validate_control(payload)
            admissions = None
            if policy.required_sha256 is None:
                admissions = _judge(tools, policy, payload)
            elif sha256 != policy.required_sha256:
                raise tools.error("compose_release_invalid")
            released, sidecars = derive_services(tools, payload, target, primary_image, images)
            rendered = render(payload, released, sidecars)
            check_bans(rendered.config, policy, tools.error)
            if admissions is not None:
                labels = _proven_labels(tools, admissions)
            result = AdmittedRelease(sha256, primary_image, rendered)
            code = "admitted"
    except Exception as exc:
        try:
            policy.report(exc.code if type(exc) is tools.error else "execution_failed", sha256, ())
        except Exception:
            pass  # the original failure is the one to raise
        if not policy.enforce:
            return None
        # A recreate keeps naming a namespace for which the release record holds no image.
        missing_record = policy.required_sha256 is not None and getattr(exc, "missing_record", False)
        if sha256 is not None and type(exc) is tools.error and exc.code not in _KEPT and not missing_record:
            raise tools.error("compose_release_invalid") from None
        raise
    try:
        policy.report(code, sha256, labels)
    except Exception:
        if policy.enforce:
            raise tools.error("compose_report_failed") from None
    return result if policy.enforce else None
