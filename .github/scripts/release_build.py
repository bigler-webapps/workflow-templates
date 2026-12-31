"""CI-only release-contract-v1 image producer with fixed-argv adapters."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

from prebuilt_release_compose import (
    LABEL_ENVIRONMENT, LABEL_PAYLOAD, LABEL_SHA256, LABEL_SOURCE, MAX_RELEASE_COMPOSE_BYTES,
)
import release_manifest
from release_manifest import ReleaseIdentity, produce_image_manifest, release_image_tag

TIMEOUT_SECONDS = 1800
MAX_INSPECT_BYTES = 128 * 1024
_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?\Z")
_NAMESPACE = re.compile(r"ghcr\.io/[a-z0-9](?:[a-z0-9-]*[a-z0-9])?/[a-z0-9][a-z0-9._-]*-backend\Z")
_REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}\Z")
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_PATH = re.compile(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\Z")


# The only diagnostics a failed run may add to its fixed code: which stage failed and a
# non-secret outcome class of a failed child command. Child output is never reported.
_STAGES = frozenset({"build_control", "docker_login", "docker_build", "docker_push",
                     "docker_inspect", "manifest"})
_DETAILS = frozenset({"timeout", "spawn_failed", "output_overflow", "reader_failed",
                      "registry_refused", "network_or_timeout", "registry_server_error", "rate_limited"})
_EXIT_DETAIL = re.compile(r"exit_(?:[0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])\Z")

# A failed push is classed by the wording of its last output line. Every phrase holds a space, so no
# repository or image name, layer id or size can select a class; unknown wording keeps the exit code.
MAX_PUSH_TAIL_BYTES = 8 * 1024
_PUSH_CLASSES = (
    ("rate_limited", re.compile(rb"(?:^|: )toomanyrequests: |\b429 Too Many Requests\b")),
    ("registry_refused", re.compile(
        rb"(?:^|: )(?:denied|unauthorized): |^error from registry: (?:denied|unauthorized)$"
        rb"|\b401 Unauthorized\b|\b403 Forbidden\b|\binsufficient_scope: |\bno basic auth credentials\b")),
    ("registry_server_error", re.compile(
        rb"\bunexpected HTTP status: 5[0-9][0-9]\b|\b500 Internal Server Error\b|\b502 Bad Gateway\b"
        rb"|\b503 Service Unavailable\b|\b504 Gateway Time-?out\b")),
    ("network_or_timeout", re.compile(
        rb"\bnet/http: (?:TLS handshake timeout|request canceled while waiting for connection)"
        rb"|\bdial tcp: lookup "
        rb"|\b(?:dial|read|write) (?:tcp|udp) .*(?:i/o timeout|connection refused|connection reset by peer"
        rb"|connection timed out|network is unreachable|no route to host|broken pipe)"
        rb"|\bClient\.Timeout exceeded |\bcontext deadline exceeded\b"
        rb'|"https://[^"]*": (?:unexpected )?EOF$')),
)


class ReleaseBuildError(RuntimeError):
    def __init__(self, code: str, *, stage: str | None = None, detail: str | None = None):
        if stage is not None and stage not in _STAGES:
            raise ValueError("invalid_diagnostic")
        if detail is not None and (not isinstance(detail, str)
                                   or (detail not in _DETAILS and not _EXIT_DETAIL.fullmatch(detail))):
            raise ValueError("invalid_diagnostic")
        super().__init__(code)
        self.stage = stage
        self.detail = detail


def _exit_detail(returncode) -> str | None:
    if isinstance(returncode, int) and not isinstance(returncode, bool) and 0 <= returncode <= 255:
        return f"exit_{returncode}"
    return None


def _push_detail(tail: bytes) -> str | None:
    """Map the error line of a failed push to a fixed class; the text itself goes nowhere."""
    lines = tail.strip().splitlines()
    if lines:
        for detail, pattern in _PUSH_CLASSES:
            if pattern.search(lines[-1].strip()):
                return detail
    return None


def _scalar(value: str, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and bool(pattern.fullmatch(value)) and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def _identity(env: dict[str, str], git_head: str) -> tuple[ReleaseIdentity, str]:
    repo, sha, ref = env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_SHA", ""), env.get("GITHUB_REF", "")
    run_id, attempt = env.get("GITHUB_RUN_ID", ""), env.get("GITHUB_RUN_ATTEMPT", "")
    wf_ref, supplied_wf_ref = env.get("GITHUB_WORKFLOW_REF", ""), env.get("RELEASE_WORKFLOW_REF", "")
    if not _scalar(repo, _REPO) or not _scalar(sha, _SHA) or git_head != sha:
        raise ReleaseBuildError("source_identity_invalid")
    if not release_manifest.valid_source_ref(repo, ref):
        raise ReleaseBuildError("source_ref_unsupported")
    if not run_id.isascii() or not run_id.isdecimal() or int(run_id) <= 0 or not attempt.isascii() or not attempt.isdecimal() or int(attempt) <= 0:
        raise ReleaseBuildError("run_identity_invalid")
    expected_prefix = repo + "/.github/workflows/"
    suffix = "@" + ref
    if not wf_ref.startswith(expected_prefix) or not wf_ref.endswith(suffix) or wf_ref != supplied_wf_ref:
        raise ReleaseBuildError("workflow_identity_invalid")
    workflow = wf_ref[len(repo) + 1 : -len(suffix)]
    if not workflow.startswith(".github/workflows/") or not _scalar(workflow, re.compile(r"\.github/workflows/[A-Za-z0-9][A-Za-z0-9._-]*\.yml\Z")):
        raise ReleaseBuildError("workflow_identity_invalid")
    owner = repo.split("/", 1)[0]
    namespace = env.get("RELEASE_IMAGE_NAMESPACE", "")
    if not _scalar(owner, _OWNER) or not _scalar(namespace, _NAMESPACE) or namespace.split("/")[1].lower() != owner.lower():
        raise ReleaseBuildError("image_namespace_invalid")
    identity = ReleaseIdentity(repo, sha, ref, workflow, int(run_id), int(attempt))
    release_image_tag(identity)  # Enforce the published identity contract before credentials.
    return identity, namespace


def _run(argv: list[str], *, env: dict[str, str], timeout: float = TIMEOUT_SECONDS, capture: bool = True, input_bytes: bytes | None = None) -> bytes:
    """Bound process duration and captured metadata; never expose child diagnostics."""
    if input_bytes is not None and capture:
        raise ReleaseBuildError("command_mode_invalid")
    process = None
    reader = None
    # Keep only a bounded tail for failure classification and the final push receipt.
    push = not capture and argv[:2] == ["docker", "push"]
    tail = bytearray()
    try:
        process = subprocess.Popen(argv, env=env,
            stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture or push else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if push else subprocess.DEVNULL)
        collected: list[bytes] = []
        read_failed = threading.Event()
        overflow = threading.Event()
        if capture:
            def read_bounded():
                try:
                    data = process.stdout.read(MAX_INSPECT_BYTES + 1)
                    collected.append(data)
                    if len(data) > MAX_INSPECT_BYTES:
                        overflow.set()
                        process.kill()
                except OSError:
                    read_failed.set()
            reader = threading.Thread(target=read_bounded, daemon=True)
            reader.start()
        elif push:
            def drain_to_tail():
                # Read to the end whatever the size, so the child never blocks on a full pipe.
                # A failed read is retried after a short pause for as long as the child runs; only
                # a failure after the child has exited ends the draining.
                while True:
                    try:
                        chunk = process.stdout.read1(65536)
                        if not chunk:
                            return
                        tail.extend(chunk)
                        del tail[:-MAX_PUSH_TAIL_BYTES]
                    except Exception:
                        read_failed.set()
                        if process.poll() is not None:
                            return
                        time.sleep(0.05)
            reader = threading.Thread(target=drain_to_tail, daemon=True)
            reader.start()
        if input_bytes is not None:
            process.communicate(input=input_bytes, timeout=timeout)
        else:
            process.wait(timeout=timeout)
        if reader:
            reader.join(timeout=1)
            if capture and (reader.is_alive() or read_failed.is_set()):
                raise ReleaseBuildError("command_failed", detail="reader_failed")
        if overflow.is_set():
            raise ReleaseBuildError("registry_metadata_too_large", detail="output_overflow")
        if process.returncode:
            detail = _push_detail(bytes(tail)) if push and not read_failed.is_set() else None
            raise ReleaseBuildError("command_failed", detail=detail or _exit_detail(process.returncode))
        if push and not reader.is_alive() and not read_failed.is_set():
            tag = argv[2].rsplit(":", 1)[1].encode("ascii")
            # One receipt line for the pushed tag; a later warning on stderr may follow it.
            receipts = re.findall(rb"(?m)^" + re.escape(tag) +
                                  rb": digest: (sha256:[0-9a-f]{64}) size: [0-9]+\r?$", tail)
            return receipts[0] if len(receipts) == 1 else b""
        return collected[0] if collected else b""
    except subprocess.TimeoutExpired:
        raise ReleaseBuildError("command_failed", detail="timeout") from None
    except OSError:
        # Only a failed Popen is a spawn failure; an I/O error on a running child has no fixed class.
        raise ReleaseBuildError("command_failed", detail="spawn_failed" if process is None else None) from None
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
            if reader:
                reader.join(timeout=1)
            if process.stdout is not None and (reader is None or not reader.is_alive()):
                process.stdout.close()
            if process.stdin is not None:
                process.stdin.close()
        # A traceback keeps this frame alive; leave no push output in it.
        tail.clear()


def _command_environment(env):
    """Only process/tool discovery and basic OS state, never job credentials."""
    allowed = ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
               "HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
    return {key: env[key] for key in allowed if key in env}


# Last-match exclusions cannot be negated by source-controlled ignore rules.
_CONTEXT_EXCLUSIONS = (".env*", "**/.env*", ".ssh", "**/.ssh", ".secrets", "**/.secrets",
                       "*.pem", "**/*.pem", "*.key", "**/*.key", "id_rsa*", "**/id_rsa*",
                       "id_ed25519*", "**/id_ed25519*", ".git", "**/.git")


def _read_build_control(path: Path) -> bytes:
    # Read only Dockerfile/ignore control files, never an environment/key file.
    try:
        resolved = path.resolve()
        if path.is_symlink() or not resolved.is_relative_to(Path.cwd().resolve()) or any(part.lower().startswith(".env") for part in resolved.parts):
            raise ReleaseBuildError("build_control_invalid")
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ReleaseBuildError("build_control_invalid")
        with path.open("rb") as source:
            raw = source.read(128 * 1024 + 1)
        if len(raw) > 128 * 1024 or b"\x00" in raw:
            raise ReleaseBuildError("build_control_invalid")
        return raw
    except Exception:
        raise ReleaseBuildError("build_control_invalid") from None


def _prepare_build_control(dockerfile: str, context: str, private: Path, sha: str, name: str = "Release.Dockerfile") -> Path:
    original = Path(dockerfile)
    if not re.fullmatch(r"(?:[A-Za-z0-9_.-]+\.)?Dockerfile(?:\.[A-Za-z0-9_-]+)?", original.name):
        raise ReleaseBuildError("build_control_invalid")
    raw = _read_build_control(original)
    if not _scalar(sha, _SHA):
        raise ReleaseBuildError("source_identity_invalid")
    # Docker ignores blank and comment lines within continuations. Reject either
    # supported escape character conservatively, including a custom escape directive.
    lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith(b"#")]
    if lines and lines[-1].endswith((b"\\", b"`")):
        raise ReleaseBuildError("build_control_invalid")
    specific = Path(str(original) + ".dockerignore")
    selected = specific if specific.exists() or specific.is_symlink() else Path(context)/".dockerignore"
    ignore = _read_build_control(selected) if selected.exists() or selected.is_symlink() else b""
    # Validate bytes rather than silently changing source ignore semantics.
    try:
        ignore.decode("utf-8", "strict")
    except UnicodeError:
        raise ReleaseBuildError("build_control_invalid") from None
    target = private / name
    target.write_bytes(raw + (b"" if raw.endswith(b"\n") else b"\n") + f"ENV APP_GIT_SHA={sha}\n".encode("ascii"))
    os.chmod(target, 0o600)
    protected = Path(str(target) + ".dockerignore")
    protected.write_bytes(ignore + b"\n" + "\n".join(_CONTEXT_EXCLUSIONS).encode("ascii") + b"\n")
    os.chmod(protected, 0o600)
    return target


def _checked_build_paths(dockerfile: str, context: str) -> None:
    if not _scalar(dockerfile, _PATH) or not _scalar(context, _PATH) or any(p in ("", ".", "..") for p in dockerfile.split("/")):
        raise ReleaseBuildError("build_path_invalid")
    if context != "." and any(p in ("", ".", "..") for p in context.split("/")):
        raise ReleaseBuildError("build_path_invalid")
    for value in (dockerfile, context):
        if len(value) > 512 or any(part.startswith("-") or part.lower().startswith(".env") for part in value.split("/")):
            raise ReleaseBuildError("build_path_invalid")
        if not (Path.cwd() / value).resolve().is_relative_to(Path.cwd().resolve()):
            raise ReleaseBuildError("build_path_invalid")


_ADDITIONAL_FIELDS = {"key", "namespace", "dockerfile", "context"}
MAX_ADDITIONAL_SPEC_BYTES = 4096


def _additional_images(env: dict[str, str], owner: str, primary: str) -> list[dict[str, str]]:
    """The further images of one release (WM-INF-122): a bounded JSON list, every field checked like the primary image's."""
    raw = env.get("RELEASE_ADDITIONAL_IMAGES", "")
    if not raw:
        return []
    try:
        if len(raw.encode("utf-8")) > MAX_ADDITIONAL_SPEC_BYTES:
            raise ValueError
        value = json.loads(raw)
        if (type(value) is not list or not 1 <= len(value) <= release_manifest.MAX_ADDITIONAL_IMAGES
                or any(type(item) is not dict or set(item) != _ADDITIONAL_FIELDS
                       or any(type(field) is not str for field in item.values()) for item in value)):
            raise ValueError
        for item in value:
            if (not _scalar(item["key"], release_manifest._ADDITIONAL_KEY) or not _scalar(item["namespace"], _NAMESPACE)
                    or item["namespace"].split("/")[1].lower() != owner.lower()):
                raise ValueError
        release_manifest.checked_additional_namespaces({item["key"]: item["namespace"] for item in value}, primary=primary)
        if len({item["key"] for item in value}) != len(value):
            raise ValueError
        return value
    except (ValueError, json.JSONDecodeError, release_manifest.ManifestError):
        raise ReleaseBuildError("additional_images_invalid") from None


def _git_environment(env: dict[str, str]) -> dict[str, str]:
    return dict(_command_environment(env), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)


def _release_compose(identity: ReleaseIdentity, env: dict[str, str], run) -> tuple[str, bytes] | None:
    """(environment, compose file) of the release, read from the verified commit (never the working tree)."""
    if identity.ref == "refs/heads/develop":
        environment = "staging"
    elif identity.ref == "refs/heads/main" or (
            identity.ref.startswith("refs/tags/") and release_manifest.valid_source_ref(identity.repository, identity.ref)):
        environment = "production"
    else:
        return None
    path = f"deploy/{environment}.prebuilt.compose.yml"
    try:
        listing = run(["git", "ls-tree", identity.sha, "--", path], env=_git_environment(env), timeout=10)
        if not listing:
            return None
        entry = rb"(?:100644|100755) blob [0-9a-f]{40,64}\t" + re.escape(path.encode("ascii")) + rb"\n"
        if not re.fullmatch(entry, listing):
            raise ValueError
        data = run(["git", "cat-file", "blob", f"{identity.sha}:{path}"], env=_git_environment(env), timeout=10)
        if not data or len(data) > MAX_RELEASE_COMPOSE_BYTES:
            raise ValueError
        data.decode("utf-8", "strict")
    except Exception:
        raise ReleaseBuildError("build_control_invalid") from None
    return environment, data


def _compose_label_args(identity: ReleaseIdentity, compose: tuple[str, bytes] | None) -> list[str]:
    """All four compose labels, or none at all when the commit holds no file."""
    if compose is None:
        return []
    environment, data = compose
    labels = ((LABEL_PAYLOAD, base64.b64encode(data).decode("ascii")), (LABEL_SHA256, hashlib.sha256(data).hexdigest()),
              (LABEL_ENVIRONMENT, environment), (LABEL_SOURCE, identity.sha))
    return [part for name, value in labels for part in ("--label", f"{name}={value}")]


def produce(env: dict[str, str], *, output_dir: Path, run=_run) -> tuple[str, bytes]:
    """Run trusted identity checks, build/push, independently inspect registry."""
    if env.get("RELEASE_CONTRACT") != "v1":
        raise ReleaseBuildError("release_contract_unsupported")
    if env.get("EXISTING_IMAGE", ""):
        raise ReleaseBuildError("existing_image_forbidden")
    identity, namespace = _identity(env, env.get("GITHUB_SHA", ""))
    try:
        head = run(["git", "rev-parse", "HEAD"], env=_git_environment(env), timeout=10).decode("ascii", "strict").strip()
    except Exception:
        raise ReleaseBuildError("source_lookup_failed") from None
    if head != identity.sha:
        raise ReleaseBuildError("source_identity_invalid")
    tag = release_image_tag(identity)
    dockerfile, context = env.get("BACKEND_DOCKERFILE", "backend/Dockerfile"), env.get("BACKEND_BUILD_CONTEXT", ".")
    # Order kept from the single-image producer: the primary paths are judged first, then the credential.
    if not _scalar(dockerfile, _PATH) or not _scalar(context, _PATH) or any(p in ("", ".", "..") for p in dockerfile.split("/")):
        raise ReleaseBuildError("build_path_invalid")
    if context != "." and any(p in ("", ".", "..") for p in context.split("/")):
        raise ReleaseBuildError("build_path_invalid")
    if not env.get("GITHUB_TOKEN"):
        raise ReleaseBuildError("required_credential_missing")
    _checked_build_paths(dockerfile, context)
    additional = _additional_images(env, identity.repository.split("/", 1)[0], namespace)
    for item in additional:
        _checked_build_paths(item["dockerfile"], item["context"])
    compose = _release_compose(identity, env, run)
    if any(ancestor.is_symlink() for ancestor in (output_dir.parent, *output_dir.parent.parents)):
        raise ReleaseBuildError("output_path_invalid")
    output_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    config_dir = None
    stage = "build_control"
    detail_seen = None
    try:
        config_dir = Path(tempfile.mkdtemp(prefix="release-docker-"))
        os.chmod(config_dir, 0o700)
        build_control = _prepare_build_control(dockerfile, context, config_dir, identity.sha)
        docker_env = dict(_command_environment(env), DOCKER_CONFIG=str(config_dir), DOCKER_BUILDKIT="1")
        stage = "docker_login"
        run(["docker", "login", "ghcr.io", "--username", env.get("GITHUB_ACTOR", "github-actions"), "--password-stdin"], env=docker_env, timeout=30, capture=False, input_bytes=env["GITHUB_TOKEN"].encode("utf-8"))
        stage = "docker_build"
        tag_ref = f"{namespace}:{tag}"
        build = ["docker", "build", "--pull",
                 "--build-arg", "VITE_SURVEY_APP_API_BASE_URL",
                 "--build-arg", "VITE_SURVEY_APP_SITE_SLUG",
                 "--label", f"org.opencontainers.image.source=https://github.com/{identity.repository}",
                 "--label", f"org.opencontainers.image.revision={identity.sha}",
                 *_compose_label_args(identity, compose),
                 "-t", tag_ref, "-f", str(build_control), context]
        if env.get("HRAM_ENGINE_READ_TOKEN"):
            build[2:2] = ["--secret", "id=hram_engine_token,env=HRAM_ENGINE_READ_TOKEN"]
        build_env = dict(docker_env)
        for name in ("VITE_SURVEY_APP_API_BASE_URL", "VITE_SURVEY_APP_SITE_SLUG"):
            build_env[name] = env.get(name, "")
        if env.get("HRAM_ENGINE_READ_TOKEN"):
            build_env["HRAM_ENGINE_READ_TOKEN"] = env["HRAM_ENGINE_READ_TOKEN"]
        run(build, env=build_env, capture=False)
        stage = "docker_push"
        def push(ref):
            digest = run(["docker", "push", ref], env=docker_env, timeout=600, capture=False)
            if not re.fullmatch(rb"sha256:[0-9a-f]{64}", digest):
                raise ReleaseBuildError("push_receipt_invalid")
            return digest.decode("ascii")

        receipts = {tag_ref: push(tag_ref)}
        # Further images of the same release: same tag and source commit, no engine token and no Vite build values.
        for item in additional:
            stage = "build_control"
            extra_control = _prepare_build_control(item["dockerfile"], item["context"], config_dir, identity.sha,
                                                   f"Release.{item['key']}.Dockerfile")
            extra_ref = f"{item['namespace']}:{tag}"
            stage = "docker_build"
            run(["docker", "build", "--pull",
                 "--label", f"org.opencontainers.image.source=https://github.com/{identity.repository}",
                 "--label", f"org.opencontainers.image.revision={identity.sha}",
                 "-t", extra_ref, "-f", str(extra_control), item["context"]], env=docker_env, capture=False)
            stage = "docker_push"
            receipts[extra_ref] = push(extra_ref)

        def resolve(repository: str, pushed_tag: str):
            nonlocal stage, detail_seen
            stage = "docker_inspect"
            try:
                raw = run(["docker", "buildx", "imagetools", "inspect", f"{repository}:{pushed_tag}", "--format", '{"name":{{json .Name}},"digest":{{json .Manifest.Digest}}}'], env=docker_env, timeout=30)
            except ReleaseBuildError as inspect_error:
                detail_seen = inspect_error.detail
                raise
            try:
                if len(raw) > MAX_INSPECT_BYTES:
                    raise ReleaseBuildError("registry_metadata_too_large")
                data = json.loads(raw)
                if not isinstance(data, dict) or set(data) != {"name", "digest"} or data["name"] != f"{repository}:{pushed_tag}":
                    raise ReleaseBuildError("registry_identity_invalid")
                digest = data["digest"]
            except (UnicodeError, json.JSONDecodeError):
                digest = None
            stage = "manifest"
            own_digest = receipts[f"{repository}:{pushed_tag}"]
            if digest != own_digest:
                raise ReleaseBuildError("registry_digest_mismatch")
            return {"repository": repository, "tag": pushed_tag, "digest": own_digest}

        stage = "manifest"
        manifest = produce_image_manifest(identity, expected_namespace=namespace, pushed_tag=tag, resolve_pushed_image=resolve,
                                          additional_namespaces={item["key"]: item["namespace"] for item in additional})
        (output_dir / "release.json").write_bytes(manifest)
        (output_dir / "image.txt").write_text(namespace + "@" + json.loads(manifest)["output"]["image"].split("@", 1)[1], encoding="ascii")
        os.chmod(output_dir / "release.json", 0o600)
        os.chmod(output_dir / "image.txt", 0o600)
        return namespace + "@" + json.loads(manifest)["output"]["image"].split("@", 1)[1], manifest
    except Exception as exc:
        shutil.rmtree(output_dir, ignore_errors=True)
        detail = exc.detail if isinstance(exc, ReleaseBuildError) else (detail_seen if stage == "docker_inspect" else None)
        raise ReleaseBuildError("release_production_failed", stage=stage, detail=detail) from None
    finally:
        if config_dir is not None:
            try:
                shutil.rmtree(config_dir)
            except OSError:
                shutil.rmtree(output_dir, ignore_errors=True)
                raise ReleaseBuildError("credential_cleanup_failed") from None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    try:
        produce(dict(os.environ), output_dir=Path(args.output_dir))
    except Exception as exc:
        code = str(exc) if isinstance(exc, ReleaseBuildError) else "release_production_failed"
        suffix = ""
        if isinstance(exc, ReleaseBuildError) and code == "release_production_failed":
            if exc.stage:
                suffix += f" stage={exc.stage}"
            if exc.detail:
                suffix += f" detail={exc.detail}"
        print(f"release-build failed: {code}{suffix}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
