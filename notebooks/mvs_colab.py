"""MVS Colab runner. Used verbatim in the shipped notebook; no Google credentials required.

The optional browser-to-desktop connection is loopback-only. It requires the user's
browser permission. Manual job upload/result import remains supported when blocked.
"""
from __future__ import annotations
import base64
import contextlib
import hashlib
import html
import io
import json
import os
from pathlib import Path, PurePosixPath
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile

REVISION = "ui-colab-3"
APP_VERSION = "1.4.0"
COMPATIBLE_CALIBRATION_VERSIONS = {APP_VERSION}
ENGINE_VERSION = "1.6.2"
FORMULA_HASH = "10a1e72218bd65ec024fc981aab9b9d0a9de8ac00db9188f9d80d54e1170598c"


def ci(obj, key, default=None):
    return next((v for k, v in obj.items() if k.lower() == key.lower()), default)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def strict_json(path):
    def invalid(value):
        raise ValueError("Non-finite JSON token: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=invalid)


def safe_extract(archive, destination, max_bytes=256 * 1024 * 1024):
    destination = Path(destination).resolve()
    with zipfile.ZipFile(archive) as z:
        total = 0
        if len(z.infolist()) > 5000:
            raise ValueError("Too many files in archive")
        for item in z.infolist():
            relative = Path(item.filename)
            if "\\" in item.filename or ":" in item.filename or item.filename.startswith("/") or bool(relative.anchor) or relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Unsafe archive member")
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Archive symlinks are not allowed")
            total += item.file_size
            if total > max_bytes:
                raise ValueError("Uncompressed archive is too large")
        destination.mkdir(parents=True, exist_ok=True)
        z.extractall(destination)


def dotnet_environment(dotnet):
    dotnet = Path(dotnet).resolve()
    env = os.environ.copy()
    env["DOTNET_ROOT"] = str(dotnet.parent)
    env["DOTNET_ROOT_X64"] = str(dotnet.parent)
    env["PATH"] = str(dotnet.parent) + os.pathsep + env.get("PATH", "")
    env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    env["DOTNET_NOLOGO"] = "1"
    return env


def cli_command(dotnet, dll, *arguments):
    # Always execute mvs.dll through the explicit host. Never rely on an apphost
    # discovering a non-system SDK installation: that caused exit 131/libhostfxr.
    return [str(Path(dotnet).resolve()), str(Path(dll).resolve()), *map(str, arguments)]


def validate_calibration(path, plan):
    try:
        state = strict_json(path)
        if ci(state, "SchemaVersion") != 2 or ci(state, "AppVersion") not in COMPATIBLE_CALIBRATION_VERSIONS or ci(state, "EngineVersion") != ENGINE_VERSION:
            return False
        if ci(state, "FormulaHash") != FORMULA_HASH or ci(state, "DatasetHash") != ci(plan, "DatasetHash"):
            return False
        if ci(state, "Repetitions") != ci(plan, "Repetitions"):
            return False
        expected = ci(plan, "SettingsHash", "")
        if expected and ci(state, "SettingsHash") != expected:
            return False
        rows = ci(state, "Rows", [])
        return len(rows) == 12 and bool(ci(state, "PayloadHash")) and bool(ci(state, "SettingsHash"))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def output_path(folder, name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Unsafe manifest path")
    parts = PurePosixPath(name)
    if parts.is_absolute() or ".." in parts.parts or "." == name:
        raise ValueError("Unsafe manifest path")
    path = (Path(folder) / name).resolve()
    if not path.is_relative_to(Path(folder).resolve()):
        raise ValueError("Manifest path escaped its run folder")
    return path


def validate_manifest(folder, dataset_hash=None, settings_hash=None):
    folder = Path(folder)
    benchmark = not (folder / "run_manifest.json").exists()
    manifest = strict_json(folder / ("benchmark_manifest.json" if benchmark else "run_manifest.json"))
    entries = ci(manifest, "files", [])
    if not isinstance(entries, list):
        raise ValueError("Invalid manifest file list")
    if benchmark:
        sums = folder / "SHA256SUMS.txt"
        if not sums.exists():
            raise ValueError("Benchmark checksum file is missing")
        checked = set()
        for line in sums.read_text().splitlines():
            if not line.strip():
                continue
            digest, name = line.split(maxsplit=1)
            name = name.lstrip(" *")
            if not re.fullmatch("[0-9a-f]{64}", digest) or sha(output_path(folder, name)) != digest:
                raise ValueError("Benchmark file checksum mismatch")
            checked.add(name)
        for name in entries:
            if name not in checked or not output_path(folder, name).is_file():
                raise ValueError("Benchmark output is not covered by checksums")
        if "benchmark_manifest.json" not in checked:
            raise ValueError("Benchmark manifest itself must have a checksum")
    else:
        for entry in entries:
            name = ci(entry, "fileName", "")
            path = output_path(folder, name)
            if sha(path) != ci(entry, "sha256"):
                raise ValueError("A result does not match its manifest: " + name)
        if dataset_hash:
            actual = ci(ci(manifest, "data", {}), "sha256") or ci(ci(manifest, "inputData", {}), "sha256")
            if actual != dataset_hash:
                raise ValueError("Result manifest belongs to different input data")
        if settings_hash and ci(ci(manifest, "calibration", {}), "settingsHash") != settings_hash:
            raise ValueError("Result manifest belongs to different calibration settings")
    return manifest


def find_run_folder(root):
    root = Path(root)
    candidates = sorted(list(root.rglob("run_manifest.json")) + list(root.rglob("benchmark_manifest.json")))
    if not candidates:
        return None
    # The parent is unique for ordinary workflow runs. If several completed retries exist,
    # prefer the most recently written manifest; every selected file is still verified.
    return max(candidates, key=lambda p: p.stat().st_mtime_ns).parent


def notebook_url():
    """Best effort only. Colab's browser/kernel APIs can change; a manual URL is allowed."""
    candidates = [os.environ.get("COLAB_JUPYTER_IP", ""), "172.28.0.12", "172.28.0.2", "127.0.0.1"]
    for host in dict.fromkeys(filter(None, candidates)):
        # These are only runtime-local Jupyter session lookups, not arbitrary URLs.
        if not re.fullmatch(r"(?:127\.0\.0\.1|172\.28\.0\.\d{1,3})", host):
            continue
        try:
            with urllib.request.urlopen("http" + "://" + host + ":9000/api/sessions", timeout=1) as response:
                sessions = json.load(response)
            for session in sessions:
                path = str(session.get("path", ""))
                match = re.search(r"(?:fileId=|/drive/)([A-Za-z0-9_-]{10,})", path)
                if match:
                    return "https://colab.research.google.com/drive/" + match.group(1)
        except Exception:
            pass
    return ""



def detect_runtime_label():
    """Report observed hardware, never an invented list of account entitlements."""
    parts = [f"CPU: {os.cpu_count() or 1}"]
    try:
        info = Path("/proc/meminfo").read_text(encoding="ascii")
        memory = re.search(r"^MemTotal:\s+(\d+)\s+kB", info, re.MULTILINE)
        if memory:
            parts.append(f"RAM: {int(memory.group(1)) / 1024 ** 2:.1f} GiB")
    except (OSError, ValueError):
        pass
    gpu = shutil.which("nvidia-smi")
    if gpu:
        try:
            names = subprocess.check_output([gpu, "--query-gpu=name", "--format=csv,noheader"],
                                            text=True, timeout=2, stderr=subprocess.DEVNULL).splitlines()
            names = [name.strip() for name in names if name.strip()]
            if names:
                parts.append("GPU: " + ", ".join(dict.fromkeys(names)))
        except (OSError, subprocess.SubprocessError):
            pass
    if any(os.environ.get(name) for name in ("COLAB_TPU_ADDR", "TPU_NAME", "TPU_WORKER_ID")):
        # Presence only: never include runtime addresses, tokens or account details.
        parts.append("TPU runtime")
    return " · ".join(parts)[:200]


# Stable transport/CLI contracts. UI revision strings are presentation, not protocols.
WIRE_NAME = "mvs-colab"
WIRE_MAJOR = 1
WIRE_MINOR = 0
LEGACY_WIRE_REVISION = "ui-colab-3"
MVS_BOOTSTRAP_API = 1
CLIENT_CAPABILITIES = ["job-zip-v1", "commands-v1", "status-sequence-v1", "status-retry-v1", "runtime-bundle-v1"]


class CompatibilityError(ValueError):
    pass


class BridgeError(ConnectionError):
    def __init__(self, code, message, status=None, retryable=False):
        self.code, self.status, self.retryable = code, status, retryable
        super().__init__(redact_connection(message))


def redact_connection(message):
    text = re.sub(r"https?://(?:127\.0\.0\.1|localhost):\d+/v1/[^\s\"'<>]+", "[private MVS code]", str(message))
    return text[:700]


def wire_descriptor():
    return {"name": WIRE_NAME, "major": WIRE_MAJOR, "minor": WIRE_MINOR,
            "minimumPeerMinor": 0, "capabilities": list(CLIENT_CAPABILITIES)}


def negotiate_transport(plan):
    if not isinstance(plan, dict):
        raise CompatibilityError("Invalid MVS job descriptor / Неверный формат задания")
    missing = object()
    wire = ci(plan, "Transport", missing)
    if wire is missing:
        if ci(plan, "Revision") != LEGACY_WIRE_REVISION:
            raise CompatibilityError("Unsupported old notebook/desktop format. Update the notebook once; use a fresh MVS code. / Обновите ноутбук и получите новый код MVS.")
        return set()  # Known ui-colab-3 adapter: status retries need fresh sequence numbers.
    if not isinstance(wire, dict) or ci(wire, "name") != WIRE_NAME:
        raise CompatibilityError("Unknown connection protocol")
    major, minor, required = ci(wire, "major"), ci(wire, "minor"), ci(wire, "minimumPeerMinor")
    if any(type(x) is not int for x in (major, minor, required)) or major != WIRE_MAJOR or minor < 0 or not 0 <= required <= WIRE_MINOR:
        raise CompatibilityError("Incompatible transport contract. Update MVS and its notebook together; scientific safety checks were not bypassed.")
    capabilities = ci(wire, "capabilities", [])
    if not isinstance(capabilities, list) or len(capabilities) > 100 or any(not isinstance(x, str) for x in capabilities):
        raise CompatibilityError("Invalid connection capabilities")
    if not {"job-zip-v1", "commands-v1", "status-sequence-v1"}.issubset(capabilities):
        raise CompatibilityError("The desktop lacks required reliable command/status capabilities")
    return set(capabilities)


def parse_cli_identity(text):
    text = text.lstrip("\ufeff").strip()
    if text.startswith("{"):
        try:
            identity = json.loads(text)
        except ValueError as error:
            raise CompatibilityError("CLI returned malformed structured identity") from error
        if not isinstance(identity, dict):
            raise CompatibilityError("CLI identity must be an object")
        contract = ci(identity, "cliProtocol", {})
        if not isinstance(contract, dict) or ci(contract, "name") != "mvs-cli" or type(ci(contract, "major")) is not int or ci(contract, "major") != 1:
            raise CompatibilityError("Unsupported CLI command contract")
        return identity
    # The 1.4.0 CLI in the reported log predates --json and ignores that flag.
    # Match exact fields, not substrings; NEVER require a UI/Colab revision in CLI output.
    header = re.search(r"^\s*MVS Analyzer\s+([^\s|]+)\s*\|\s*engine\s+([^\s|]+)\s*\|", text, re.MULTILINE)
    formula = re.search(r"^\s*Formula SHA256:\s*([0-9a-fA-F]{64})\s*$", text, re.MULTILINE)
    if not header or not formula:
        raise CompatibilityError("Cannot read CLI identity. The binary may be incomplete; rebuild from this job's source.")
    return {"appVersion": header.group(1), "engineVersion": header.group(2), "formulaHash": formula.group(1).lower(),
            "stateSchema": 2, "legacy": True,
            "cliProtocol": {"name": "mvs-cli", "major": 1, "capabilities": ["calibrate", "analyze", "state-check", "variance", "melsm", "estimation", "benchmark"]}}


def validate_cli_identity(text, plan):
    identity = parse_cli_identity(text)
    expected = {"appVersion": ci(plan, "AppVersion", APP_VERSION), "engineVersion": ci(plan, "EngineVersion", ENGINE_VERSION),
                "formulaHash": ci(plan, "FormulaHash", FORMULA_HASH), "stateSchema": ci(plan, "StateSchema", 2)}
    for key, value in expected.items():
        actual = ci(identity, key)
        if key == "stateSchema" and (type(actual) is not int or type(value) is not int) or actual != value:
            raise CompatibilityError(f"CLI {key} mismatch: expected {value}, received {actual}. Use this job's matching scientific source; UI labels are ignored.")
    # This fallback represents an explicitly tested legacy release, not arbitrary future binaries.
    if ci(identity, "legacy", False) and (expected["appVersion"], expected["engineVersion"]) != ("1.4.0", "1.6.0"):
        raise CompatibilityError("A newer scientific release must publish structured CLI identity")
    capabilities = ci(ci(identity, "cliProtocol", {}), "capabilities", [])
    if not isinstance(capabilities, list) or any(not isinstance(x, str) for x in capabilities):
        raise CompatibilityError("Invalid CLI capabilities")
    kind = ci(plan, "Kind", "standard")
    required = {"state-check", "calibrate", "analyze"} if kind == "standard" else {kind}
    if not required.issubset(capabilities):
        raise CompatibilityError("CLI lacks commands required for this job: " + ", ".join(sorted(required - set(capabilities))))
    return identity


def browser_request(base, route, packet=None, attempts=None):
    if not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/v1/[0-9a-f]{64}", base):
        raise ValueError("Invalid MVS connection code; copy the complete code from MVS")
    port = int(urllib.parse.urlsplit(base).port or 0)
    if not 1 <= port <= 65535 or route not in {"hello", "job", "request", "status"}:
        raise ValueError("Invalid MVS endpoint")
    from google.colab import output
    attempts = (3 if packet is None else 1) if attempts is None else attempts
    if type(attempts) is not int or not 1 <= attempts <= 5:
        raise ValueError("Invalid retry budget")
    payload = json.dumps(packet, separators=(",", ":"), allow_nan=False) if packet is not None else None
    # No ambient credentials, no Google cookie access, no browser security flags.
    script = """(async () => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 10000);
      try {
        const response = await fetch(URL, {method: METHOD, headers: HEADERS, body: BODY,
          credentials: 'omit', cache: 'no-store', redirect: 'error', signal: controller.signal});
        let value = null;
        try { value = await response.json(); } catch (_) {}
        if (!response.ok) return {ok: false, status: response.status, error: value && value.error};
        if (!value || typeof value !== 'object') return {ok: false, status: 200, error: {code: 'invalid_response', message: 'MVS returned invalid JSON', retryable: false}};
        return {ok: true, value};
      } catch (error) { return {ok: false, status: 0, error: {code: 'browser_unreachable', message: String(error), retryable: true}}; }
      finally { clearTimeout(timer); }
    })()"""
    script = script.replace("URL", json.dumps(base + "/" + route)).replace("METHOD", json.dumps("POST" if packet is not None else "GET"))
    script = script.replace("HEADERS", json.dumps({"Content-Type": "application/json"} if packet is not None else {})).replace("BODY", json.dumps(payload) if payload is not None else "undefined")
    for attempt in range(attempts):
        try:
            reply = output.eval_js(script, timeout_sec=13)
        except Exception as error:
            reply = {"ok": False, "status": 0, "error": {"code": "browser_unreachable", "message": str(error), "retryable": True}}
        if isinstance(reply, dict) and reply.get("ok"):
            value = reply.get("value")
            if not isinstance(value, dict):
                raise BridgeError("invalid_response", "MVS response must be an object", retryable=False)
            return value
        reply = reply if isinstance(reply, dict) else {}
        status = reply.get("status", 0)
        detail = reply.get("error")
        detail = detail if isinstance(detail, dict) else {"message": str(detail or "No browser response")}
        code = detail.get("code") or {403: "connection_revoked", 404: "unknown_route", 409: "status_conflict", 413: "payload_too_large", 426: "incompatible_transport"}.get(status, "request_rejected" if status else "browser_unreachable")
        retryable = status in (0, 408, 429, 500, 502, 503, 504) and detail.get("retryable", True) is not False
        message = detail.get("message", "")
        if status == 403:
            message = "MVS rejected this code (403). Copy a fresh code from the open MVS app and reconnect. / Получите новый код подключения в MVS."
        elif not status:
            message = "Cannot reach MVS through this browser. Run this browser on the same computer as MVS; keep MVS and this tab open; allow local-network access for Colab. Check VPN/proxy/firewall rules without disabling browser security. / Нет связи с MVS: проверьте разрешение локальной сети. " + message
        elif not message:
            message = f"MVS rejected the request (HTTP {status}, {code}). Update the notebook if the connection format is unsupported."
        if status and status != 403:
            message = f"HTTP {status} [{code}]: " + message
        failure = BridgeError(code, message, status, retryable)
        if not retryable or attempt + 1 == attempts:
            raise failure
        time.sleep(min(2, .5 * 2 ** attempt))


def backup_directory():
    return Path(os.environ.get("MVS_BACKUP_DIR", "/content/MVS_Backups"))


def backup_process_environment(dotnet=None, job_key=""):
    env = dotnet_environment(dotnet) if dotnet else os.environ.copy()
    env["MVS_BACKUP_DIR"] = str(backup_directory())
    env["MVS_BACKUP_JOB"] = job_key
    return env


def changed_backup(acknowledged, active_kind, job_key=""):
    """Read one immutable snapshot; advance the cursor only after desktop ACK.

    The desktop copy, not ephemeral /content, protects against VM deletion.
    """
    folder = backup_directory()
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("*.mvsbackup"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        if path.name.endswith(".previous.mvsbackup"):
            continue
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
        if acknowledged.get(path.name) == stamp:
            continue
        if stamp[1] > 64 * 1024 * 1024:
            raise ValueError("Backup exceeds transfer limit; retain the last desktop copy.")
        content = path.read_bytes()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sorted(archive.namelist()) != ["SHA256SUMS.txt", "backup.json"]:
                raise ValueError("Unexpected backup structure")
            if archive.getinfo("backup.json").file_size > 64 * 1024 * 1024 or archive.getinfo("SHA256SUMS.txt").file_size > 256:
                raise ValueError("Backup expansion limit exceeded")
            payload = archive.read("backup.json")
            if archive.read("SHA256SUMS.txt").decode().strip() != hashlib.sha256(payload).hexdigest() + "  backup.json":
                raise ValueError("Backup checksum mismatch")
            def invalid(value):
                raise ValueError("Invalid JSON constant: " + value)
            document = json.loads(payload, parse_constant=invalid)
            if ci(document, "OriginJob", "") != job_key:
                continue
            kind = ci(ci(document, "Request", {}), "Kind")
            if kind not in ({"calibrate", "analyze"} if active_kind == "standard" else {active_kind}):
                continue
        return path.name, stamp, content
    return None


def fetch_job_archive(connection):
    response = browser_request(connection, "job")
    value = response.get("archive")
    if not isinstance(value, str) or len(value) > 140 * 1024 * 1024:
        raise ValueError("Invalid or oversized MVS job transfer")
    try:
        data = base64.b64decode(value, validate=True)
    except ValueError as error:
        raise ValueError("Damaged MVS job transfer") from error
    if len(data) > 100 * 1024 * 1024:
        raise ValueError("Job transfer is too large; use manual upload")
    return data


def job_runtime_type(archive_bytes, fallback):
    """Load only the controller explicitly supplied by the approved local MVS job.

    No arbitrary URL, pip package or GitHub-main auto-update. A checksum establishes
    consistency with the prepared job, not third-party authenticity.
    """
    import types
    import sys
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = archive.namelist()
        if len(names) > 5000 or len(names) != len(set(names)):
            raise CompatibilityError("Invalid/duplicate MVS archive entries")
        def read(name, maximum):
            try:
                info = archive.getinfo(name)
            except KeyError as error:
                raise CompatibilityError("Controller bundle is incomplete: " + name) from error
            if info.file_size > maximum or info.is_dir() or (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise CompatibilityError("Invalid controller bundle member")
            with archive.open(info) as stream:
                value = stream.read(maximum + 1)
            if len(value) > maximum:
                raise CompatibilityError("Oversized controller bundle member")
            return value
        if "runtime/manifest.json" not in names:
            return fallback  # Tested older MVS 1.4.0 job; use this notebook's compatible adapter.
        descriptor = json.loads(read("runtime/manifest.json", 65536))
        if not isinstance(descriptor, dict) or type(ci(descriptor, "schema")) is not int or ci(descriptor, "schema") != 1 or type(ci(descriptor, "bootstrapApi")) is not int or ci(descriptor, "bootstrapApi") != MVS_BOOTSTRAP_API or ci(descriptor, "path") != "runtime/mvs_colab.py":
            raise CompatibilityError("Unsupported controller bootstrap format. Update the notebook once.")
        if not isinstance(ci(descriptor, "transport"), dict):
            raise CompatibilityError("Controller did not declare its transport contract")
        negotiate_transport({"Transport": ci(descriptor, "transport")})
        plan = json.loads(read("colab_job.json", 65536))
        for name in ("appVersion", "engineVersion", "formulaHash", "stateSchema"):
            expected = ci(descriptor, name)
            valid = (type(expected) is int and expected > 0) if name == "stateSchema" else isinstance(expected, str) and 0 < len(expected) <= 100
            if name == "formulaHash":
                valid = isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected)
            if not valid or ci(plan, name) != expected:
                raise CompatibilityError("The supplied controller does not match the job: " + name)
        code = read("runtime/mvs_colab.py", 1024 * 1024)
        digest = hashlib.sha256(code).hexdigest()
        if ci(descriptor, "sha256") != digest:
            raise CompatibilityError("Controller checksum mismatch; the code was NOT executed")
    name = "mvs_job_runtime_" + digest[:24]
    module = types.ModuleType(name)
    module.__file__ = "mvs_job_runtime.py"
    sys.modules[name] = module
    try:
        exec(compile(code.decode("utf-8-sig"), module.__file__, "exec"), module.__dict__)
        runtime_type = getattr(module, "Workspace", None)
        if getattr(module, "MVS_BOOTSTRAP_API", None) != MVS_BOOTSTRAP_API or not isinstance(runtime_type, type):
            raise CompatibilityError("Controller does not implement the declared bootstrap API")
        return runtime_type
    except BaseException:
        sys.modules.pop(name, None)
        raise


def bootstrap_workspace(connection, ref="main", mode="standard", desktop_control=True, previous=None):
    if previous is not None and getattr(previous, "controls_ready", False):
        raise RuntimeError("Stop the old controller cell before reconnecting / Сначала остановите старую ячейку")
    archive = fetch_job_archive(connection) if connection else None
    runtime_type = job_runtime_type(archive, Workspace) if archive is not None else Workspace
    workspace = runtime_type(connection=connection, ref=ref, mode=mode, desktop_control=desktop_control)
    workspace._prefetched_archive = archive
    if previous is not None and connection and connection == getattr(previous, "connection", "") and (
            getattr(previous, "wire_major", None) == WIRE_MAJOR or getattr(previous, "protocol", "") == LEGACY_WIRE_REVISION):
        workspace.epoch = previous.epoch
        workspace.sequence = previous.sequence
        workspace.command_id = previous.command_id
        workspace.url = workspace.url or previous.url
    elif previous is not None and not connection:
        workspace.manual_job = getattr(previous, "manual_job", "")
    return workspace


# Ownership never transfers implicitly: a new runtime needs a fresh desktop code.
RECONNECT_ERROR_CODES = frozenset({
    "connection_revoked", "runtime_conflict", "status_conflict", "stale_status", "wrong_job",
})


def finish_notebook_session(workspace, message, phase="offline"):
    """Best-effort final status, including after a user interrupts a running cell."""
    failure = getattr(workspace, "connection_error", None)
    workspace.controls_ready = False
    workspace.phase = phase
    workspace.percent = None
    workspace.message = message
    try:
        workspace.send()
    except (Exception, KeyboardInterrupt) as error:
        # A failed final notification must not require interrupting the cell again.
        print("Final MVS status could not be delivered / Не удалось передать финальный статус: " + redact_connection(error))
    finally:
        if failure is not None:
            workspace.connection_error = failure
    workspace.show_monitor()


def run_notebook_cell(namespace, ref="main", mode="standard", desktop_control=True, prompt=None):
    """Resume remembered ownership or ask for a new code, with bounded recovery.

    Keep the workspace in the notebook namespace before activation so that an
    interrupted SDK preparation can resume its epoch and sequence. Credentials
    stay in memory; a lost Python context never steals an existing desktop lease.
    """
    if prompt is None:
        from getpass import getpass
        prompt = getpass
    workspace = None
    for attempt in range(2):
        previous = namespace.get("mvs")
        if previous is not None and getattr(previous, "controls_ready", False):
            print("Stop the running controller cell first / Сначала остановите работающую ячейку контроллера.")
            return previous
        error = getattr(previous, "connection_error", None)
        rejected = getattr(error, "code", "") in RECONNECT_ERROR_CODES
        changed_mode = previous is not None and getattr(previous, "desktop_control", desktop_control) != desktop_control
        ask = previous is None or rejected or changed_mode
        code = getattr(previous, "connection", "")
        try:
            if ask:
                if (previous is None and desktop_control) or rejected:
                    print("If this code was already used in another or restarted runtime, stop that controller and choose More → Reconnect with a new code in MVS. / Если код уже использовался в другой или перезапущенной среде, остановите прежний контроллер и выберите в MVS «Ещё → Переподключить с новым кодом».")
                code = prompt("MVS connection code / Код подключения (empty = manual upload / пусто = ручная загрузка): ").strip()
                if rejected and code and code == getattr(previous, "connection", ""):
                    print("This code cannot be resumed. Get a NEW code from MVS; the old controller was not replaced. / Этот код нельзя продолжить. Получите НОВЫЙ код в MVS; прежний контроллер не подменён.")
                    return previous
            workspace = bootstrap_workspace(connection=code, ref=ref, mode=mode,
                                            desktop_control=desktop_control, previous=previous)
            namespace["mvs"] = workspace
            namespace["RunCancelled"] = getattr(workspace, "cancel_exception", RunCancelled)
            workspace.activate()
            break
        except KeyboardInterrupt:
            if workspace is not None:
                finish_notebook_session(workspace, "Cell stopped; rerun it to resume / Ячейка остановлена; запустите её снова для продолжения.")
            print("Stopped. Saved files remain / Остановлено. Сохранённые файлы остаются.")
            return workspace or previous
        except (ConnectionError, TimeoutError) as failure:
            remembered = workspace if workspace is not None else previous
            if remembered is not None:
                remembered.connection_error = failure
                finish_notebook_session(remembered, "Connection needs attention; saved files remain / Требуется восстановить связь; файлы сохранены.")
            print(redact_connection(failure))
            if getattr(failure, "code", "") in RECONNECT_ERROR_CODES and attempt == 0 and remembered is not None:
                workspace = None
                continue
            print("Rerun this cell after restoring access to MVS. No results were deleted. / Восстановите доступ к MVS и повторите запуск ячейки. Результаты не удалены.")
            return remembered
        except Exception as failure:
            cancel_type = getattr(workspace, "cancel_exception", RunCancelled)
            if isinstance(failure, cancel_type):
                finish_notebook_session(workspace, "Calculation stopped; saved files remain / Расчёт остановлен; сохранённые файлы остаются.")
                return workspace
            if workspace is not None:
                finish_notebook_session(workspace, "Preparation failed; see the error / Подготовка не завершена; см. ошибку.", phase="failed")
            raise  # Do not hide corrupt data, incompatible science or failed builds.
    else:
        return workspace

    try:
        if workspace.connection and desktop_control:
            workspace.serve()
        else:
            workspace.calibrate()
    except KeyboardInterrupt:
        finish_notebook_session(workspace, "Cell stopped; rerun it to resume / Ячейка остановлена; запустите её снова для продолжения.")
        print("Stopped. Saved files remain / Остановлено. Сохранённые файлы остаются.")
    except Exception as failure:
        if isinstance(failure, getattr(workspace, "cancel_exception", RunCancelled)):
            finish_notebook_session(workspace, "Calculation stopped; saved files remain / Расчёт остановлен; сохранённые файлы остаются.")
        else:
            finish_notebook_session(workspace, "Operation failed; see the error / Операция не завершена; см. ошибку.", phase="failed")
            raise
    return workspace


def source_bundle_valid(source_zip, source):
    """Verify cached source against the exact archive's file registry before compiling it."""
    try:
        with zipfile.ZipFile(source_zip) as z:
            info = z.getinfo("SOURCE_PAYLOAD.json")
            if info.file_size > 1024 * 1024:
                raise CompatibilityError("Oversized source registry")
            metadata = json.loads(z.read(info))
        files = ci(metadata, "sha256", {})
        if not isinstance(files, dict) or not files or len(files) > 5000:
            raise CompatibilityError("Invalid source registry")
        return all(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) and
                   sha(output_path(source, name)) == digest for name, digest in files.items())
    except FileNotFoundError:
        return False


def cli_cache_valid(binary, source_hash):
    try:
        receipt = strict_json(Path(binary) / "BUILD_RECEIPT.json")
        files = ci(receipt, "files", {})
        return ci(receipt, "sourceSha256") == source_hash and isinstance(files, dict) and set(files) == {"mvs.dll", "mvs.deps.json", "mvs.runtimeconfig.json"} and all(
            sha(Path(binary) / name) == digest for name, digest in files.items())
    except (OSError, ValueError, TypeError, AttributeError):
        return False


class RunCancelled(Exception):
    """An explicitly acknowledged desktop cancellation, not a notebook interruption."""


class Workspace:
    cancel_exception = RunCancelled
    def __init__(self, root="/content/mvs-work", connection="", manual_job="", ref="main", mode="standard", desktop_control=False):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.connection = connection.strip()
        self.manual_job = manual_job
        self.ref = ref
        self.mode = mode
        self.desktop_control = desktop_control
        self.epoch = uuid.uuid4().hex
        self.url = notebook_url()
        self.phase = "ready"
        self.last_notice = ""
        self.plan = {}
        self.folder = None
        self.dotnet = None
        self.dll = None
        self.protocol = REVISION
        self.wire_major = WIRE_MAJOR
        self.peer_capabilities = set()
        self.connection_error = None
        self._prefetched_archive = None
        self._pending_download = None
        self.sequence = 0
        self.command_id = ""
        self.percent = None
        self.message = ""
        self.controls_ready = False
        self.runtime_label = detect_runtime_label()
        self._monitor = None
        self._files_pending = False

    def activate(self):
        if self.connection:
            archive_bytes = self._prefetched_archive if getattr(self, "_prefetched_archive", None) is not None else fetch_job_archive(self.connection)
            self._prefetched_archive = None
        elif self.mode in {"benchmark", "estimation"} and not self.manual_job:
            arguments = ["--profile", "quick", "--threads", "2"] if self.mode == "benchmark" else []
            key = hashlib.sha256((self.mode + REVISION + json.dumps(arguments)).encode()).hexdigest()
            plan = {"Key": key, "Kind": self.mode, "DatasetHash": "synthetic", "SettingsHash": "", "Repetitions": 2000,
                    "Arguments": arguments, "RequestedAction": "analyze"}
            memory = io.BytesIO()
            with zipfile.ZipFile(memory, "w") as z:
                z.writestr("colab_job.json", json.dumps(plan))
            archive_bytes = memory.getvalue()
        else:
            if not self.manual_job:
                from google.colab import files
                uploaded = files.upload()
                if len(uploaded) != 1:
                    raise ValueError("Choose one MVS job ZIP or one CSV/TSV file")
                self.manual_job = next(iter(uploaded))
            archive_bytes = Path(self.manual_job).read_bytes()
        if zipfile.is_zipfile(io.BytesIO(archive_bytes)):
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z:
                # A desktop job always uses a flat root. Legacy one-root bundles are normalized.
                if "colab_job.json" in z.namelist():
                    plan = json.loads(z.read("colab_job.json"))
                else:
                    names = [n for n in z.namelist() if n.endswith("job.json") and not n.endswith("colab_job.json")]
                    if len(names) != 1:
                        raise ValueError("This ZIP is not an MVS job archive")
                    job = json.loads(z.read(names[0]))
                    plan = {"Key": hashlib.sha256(archive_bytes).hexdigest(), "Kind": "standard", "DatasetHash": ci(job, "DatasetHash"),
                            "SettingsHash": "", "Repetitions": ci(job, "Repetitions"), "Arguments": [], "RequestedAction": "calibrate"}
            self.peer_capabilities = negotiate_transport(plan) if self.connection else set()
            key = ci(plan, "Key", "")
            if not re.fullmatch("[0-9a-f]{64}", key):
                raise ValueError("Invalid job identity")
            folder = self.root / key
            # Keep successful outputs; uploading a job again is not permission to overwrite them.
            incoming = self.root / ("incoming-" + uuid.uuid4().hex)
            safe_extract(io.BytesIO(archive_bytes), incoming)
            if not (incoming / "job.json").exists():
                nested = list(incoming.glob("*/job.json"))
                if len(nested) == 1:
                    incoming = nested[0].parent
            folder.mkdir(exist_ok=True)
            for item in incoming.rglob("*"):
                if item.is_file():
                    relative = item.relative_to(incoming)
                    destination = folder / relative
                    if relative.parts[0] in {"calibration", "analysis"} and destination.exists():
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, destination)
            self.plan, self.folder = plan, folder
            if (folder / "job.json").exists():
                self.job = strict_json(folder / "job.json")
                self.input = folder / ci(self.job, "Dataset")
                if self.input.parent.resolve() != folder.resolve() or sha(self.input) != ci(plan, "DatasetHash"):
                    raise ValueError("Input hash differs from the job")
            else:
                self.job, self.input = {}, None
        else:
            if self.mode not in {"standard", "variance", "melsm"}:
                raise ValueError("Use a desktop job for a synthetic study")
            digest = hashlib.sha256(archive_bytes).hexdigest()
            key = hashlib.sha256((digest + self.mode + REVISION).encode()).hexdigest()
            self.folder = self.root / key
            self.folder.mkdir(exist_ok=True)
            self.input = self.folder / "data.csv"
            self.input.write_bytes(archive_bytes)
            self.job = {}
            self.plan = {"Key": key, "Kind": self.mode, "DatasetHash": digest, "SettingsHash": "", "Repetitions": 2000,
                         "Arguments": [], "RequestedAction": "calibrate"}
        self.phase = "preparing"
        self.controls_ready = bool(self.connection and getattr(self, "desktop_control", False))
        self.percent = None
        self.message = "Preparing the exact CLI from this job / Подготовка CLI задания"
        try:
            if not self.send():
                raise self.connection_error or ConnectionError(self.last_notice or "MVS is unreachable. Copy a fresh connection code and allow browser local-network access.")
            self.install_cli()
            self.prepare_calibration()
            self.send(include_files=True)
        except (KeyboardInterrupt, RunCancelled):
            self.phase = "cancelled"; self.controls_ready = False; self.send(); raise
        except Exception:
            self.phase = "failed"; self.controls_ready = False; self.send(); raise
        self.show_monitor()
        return self

    @property
    def state_path(self):
        return self.folder / "calibration" / "calibration_state.json"

    def has_calibration(self):
        return bool(self.folder) and validate_calibration(self.state_path, self.plan)

    def packet(self, phase=None, include_files=False):
        self.sequence += 1
        packet = {"key": ci(self.plan, "Key"), "epoch": self.epoch, "phase": phase or self.phase,
                  "notebookUrl": self.url, "revision": LEGACY_WIRE_REVISION, "transport": wire_descriptor(), "commandId": self.command_id,
                  "sequence": self.sequence, "percent": self.percent, "message": self.message[:500],
                  "runtime": self.runtime_label[:200], "controlsReady": self.controls_ready}
        if include_files and self.has_calibration():
            packet["calibrationBase64"] = base64.b64encode(self.state_path.read_bytes()).decode()
        result_folder = find_run_folder(self.folder / "analysis")
        result = result_folder / "results.json" if result_folder else self.folder / "analysis" / "results.json"
        if include_files and result.exists():
            validate_manifest(result.parent, ci(self.plan, "DatasetHash"), ci(self.plan, "SettingsHash"))
            packet["resultsBase64"] = base64.b64encode(result.read_bytes()).decode()
            packet["manifestBase64"] = base64.b64encode((result.parent / "run_manifest.json").read_bytes()).decode()
        self._backup_packet = None
        if "portable-backup-v1" in getattr(self, "peer_capabilities", set()):
            try:
                item = changed_backup(getattr(self, "_backup_acknowledged", {}), ci(self.plan, "Kind"), ci(self.plan, "Key"))
                self._backup_warning = ""
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                # A mirror/read failure is not permission to kill the scientific child process.
                item = None
                warning = "Backup mirror unavailable; calculation continues, last desktop copy retained / Передача бэкапа недоступна; расчёт продолжается, последняя копия на ПК сохранена: " + str(error)
                if warning != getattr(self, "_backup_warning", ""):
                    print(warning)
                self._backup_warning = warning
            if item:
                name, stamp, content = item
                packet["backupBase64"] = base64.b64encode(content).decode()
                self._backup_packet = (name, stamp)
        return packet

    def send(self, include_files=False):
        if not self.connection or not self.plan:
            return True
        self._files_pending = self._files_pending or include_files
        # File corruption is not a connection outage. Do not hide failed scientific validation.
        packet = self.packet(include_files=self._files_pending)
        try:
            if "status-retry-v1" in getattr(self, "peer_capabilities", set()):
                browser_request(self.connection, "status", packet, attempts=3)
            else:
                browser_request(self.connection, "status", packet)
            self._files_pending = False
            item = getattr(self, "_backup_packet", None)
            if item:
                if not hasattr(self, "_backup_acknowledged"):
                    self._backup_acknowledged = {}
                self._backup_acknowledged[item[0]] = item[1]
                print("✓ Backup copied to MVS / Бэкап сохранён на компьютере: MVS_Backups")
            self.connection_error = None
            self.last_notice = ""
            if self._monitor is not None:
                self.show_monitor()
            return True
        except (ConnectionError, TimeoutError) as error:
            self.connection_error = error
            notice = redact_connection(error) + " Results already computed stay in this runtime / Готовые результаты остаются в среде."
            if notice != self.last_notice:
                print(notice)
                self.last_notice = notice
            return False

    def progress_line(self, line):
        match = re.match(r"^\s*(\d{1,3})%\s+(.+)$", line.strip())
        if match and 0 <= int(match.group(1)) <= 100:
            # 100% is reserved for validated output, not the last arithmetic iteration.
            self.percent = min(99, int(match.group(1)))
            self.message = match.group(2)[:500]

    def poll_cancel(self):
        if not self.connection or not self.controls_ready:
            return
        try:
            pending = browser_request(self.connection, "request")
        except (ConnectionError, TimeoutError):
            return  # Connection loss is not permission to discard a running calculation.
        if ci(pending, "Key") != ci(self.plan, "Key"):
            raise RuntimeError("The connected job changed unexpectedly; reconnect explicitly.")
        self.peer_capabilities = negotiate_transport(pending)
        command = ci(pending, "CommandId", "")
        if ci(pending, "RequestedAction") == "cancel" and command != self.command_id and re.fullmatch(r"[0-9a-f]{64}", command):
            self.command_id = command
            self.phase = "cancelling"
            self.message = "Stopping the process / Остановка процесса"
            self.send()
            raise RunCancelled("Cancelled from MVS / Отменено в MVS")

    @staticmethod
    def stop_process(process):
        if process.poll() is not None:
            return
        if os.name == "nt":
            for action, wait in ((process.terminate, 3), (process.kill, 2)):
                try:
                    action()
                except ProcessLookupError:
                    return
                try:
                    process.wait(timeout=wait)
                    return
                except subprocess.TimeoutExpired:
                    continue
            raise RuntimeError("The child process did not stop; interrupt the Colab runtime.")
        for sig, wait in ((signal.SIGINT, 3), (signal.SIGTERM, 2), (signal.SIGKILL, 2)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                return
            try:
                process.wait(timeout=wait)
                return
            except subprocess.TimeoutExpired:
                continue
        raise RuntimeError("The child process did not stop; interrupt the Colab runtime.")

    def run_process(self, command, allow_diagnostic=False):
        print("$", shlex.join(list(map(str, command))))
        print("Backups / Бэкапы: " + str(backup_directory() / "MVS_Backups.zip"))
        if not self.connection or "portable-backup-v1" not in getattr(self, "peer_capabilities", set()):
            print("WARNING: no desktop backup mirror. Files in /content disappear if Colab deletes the runtime. / Нет копии на компьютере: при удалении среды локальные файлы Colab пропадут.")
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", errors="replace", start_new_session=(os.name != "nt"),
                                   env=backup_process_environment(self.dotnet, ci(self.plan, "Key")))
        output_queue = queue.Queue()
        def read_lines():
            try:
                for line in process.stdout:
                    output_queue.put(line)
            finally:
                process.stdout.close()
        reader = threading.Thread(target=read_lines, daemon=True)
        reader.start()
        last_ping = 0
        try:
            while process.poll() is None or reader.is_alive() or not output_queue.empty():
                try:
                    line = output_queue.get(timeout=.2)
                    print(line, end="")
                    self.progress_line(line)
                except queue.Empty:
                    pass
                if time.monotonic() - last_ping > 2:
                    self.send()
                    self.poll_cancel()
                    last_ping = time.monotonic()
            code = process.wait()
            if code != 0 and not (allow_diagnostic and code == 2):
                raise RuntimeError(f"The step failed with exit code {code}; see the message above. No success status was recorded.")
            if code == 2:
                print("Diagnostic report saved; a model diagnostic/benchmark threshold was not satisfied. Inspect it before use.")
            return code
        except BaseException:
            self.stop_process(process)
            raise
        finally:
            reader.join(timeout=2)

    def inspect_cli(self, dll):
        text = subprocess.check_output(cli_command(self.dotnet, dll, "version", "--json"),
                                       env=dotnet_environment(self.dotnet), text=True, timeout=20,
                                       stderr=subprocess.STDOUT)
        return validate_cli_identity(text, self.plan)

    def prepare_cli_binary(self, source, source_hash):
        binary = Path(source) / "colab-publish"
        self.dll = binary / "mvs.dll"
        if cli_cache_valid(binary, source_hash):
            try:
                identity = self.inspect_cli(self.dll)
                print("CLI verified:", ci(identity, "appVersion"), "· engine", ci(identity, "engineVersion"))
                return
            except (OSError, subprocess.SubprocessError, CompatibilityError):
                print("Cached CLI is stale/incomplete. Rebuilding this job's exact source once.")
        stage = Path(source) / ("colab-build-" + uuid.uuid4().hex)
        backup = Path(source) / ("colab-previous-" + uuid.uuid4().hex)
        try:
            self.run_process([str(self.dotnet), "publish", str(Path(source) / "MvsAnalyzer.Cli/MvsAnalyzer.Cli.csproj"),
                              "-c", "Release", "-o", str(stage), "--nologo", "-v", "minimal", "-p:UseAppHost=false"])
            identity = self.inspect_cli(stage / "mvs.dll")
            files = {name: sha(stage / name) for name in ("mvs.dll", "mvs.deps.json", "mvs.runtimeconfig.json")}
            (stage / "BUILD_RECEIPT.json").write_text(json.dumps({"sourceSha256": source_hash, "files": files,
                                                                 "identity": identity}, indent=2), encoding="utf-8")
            if binary.exists():
                binary.rename(backup)
            try:
                stage.rename(binary)
            except BaseException:
                if backup.exists() and not binary.exists():
                    backup.rename(binary)
                raise
            if backup.exists():
                shutil.rmtree(backup)
            self.dll = binary / "mvs.dll"
            print("CLI verified:", ci(identity, "appVersion"), "· engine", ci(identity, "engineVersion"))
        finally:
            if stage.exists():
                shutil.rmtree(stage)

    def install_cli(self):
        self.dotnet = Path("/content/dotnet/dotnet")
        # An existing host is not proof that SDK 8 survived a partial installation.
        usable = False
        if self.dotnet.is_file():
            try:
                sdks = subprocess.check_output([str(self.dotnet), "--list-sdks"], text=True,
                                               timeout=15, env=dotnet_environment(self.dotnet), stderr=subprocess.STDOUT)
                usable = any(line.startswith("8.") for line in sdks.splitlines())
            except (OSError, subprocess.SubprocessError):
                pass
        if not usable:
            script = self.root / "dotnet-install.sh"
            for attempt in range(3):
                try:
                    with urllib.request.urlopen("https://dot.net/v1/dotnet-install.sh", timeout=15) as response:
                        script.write_bytes(response.read())
                    break
                except OSError:
                    if attempt == 2:
                        raise RuntimeError("Cannot download the .NET SDK installer. This is a network error, not a notebook/CLI version mismatch.")
                    self.send(); time.sleep(attempt + 1)
            self.run_process(["bash", str(script), "--channel", "8.0", "--install-dir", str(self.dotnet.parent), "--no-path"])
        os.environ.update({k: v for k, v in dotnet_environment(self.dotnet).items() if k in {"PATH", "DOTNET_ROOT", "DOTNET_ROOT_X64", "DOTNET_CLI_TELEMETRY_OPTOUT"}})
        source_zip = self.folder / "cli-source.zip"
        source_hash = sha(source_zip) if source_zip.exists() else hashlib.sha256(self.ref.encode()).hexdigest()
        source = self.root / "sources" / source_hash
        if source_zip.exists():
            if not source_bundle_valid(source_zip, source):
                safe_extract(source_zip, source)
            if not source_bundle_valid(source_zip, source):
                raise CompatibilityError("The supplied CLI source fails its file checksums. Do not repair scientific hashes automatically.")
        else:
            if not (source / ".git").exists():
                source.parent.mkdir(parents=True, exist_ok=True)
                self.run_process(["git", "clone", "--depth", "1", "--branch", self.ref,
                                  "https://github.com/d1d2dopamine/MVS-Analyzer.git", str(source)])
            revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True, timeout=15).strip()
            print("Source revision:", revision)
            source_hash = revision
        self.prepare_cli_binary(source, source_hash)

    def refresh(self):
        if self.connection:
            pending = browser_request(self.connection, "request")
            if ci(pending, "Key") != ci(self.plan, "Key"):
                raise RuntimeError("The job identity changed. Reconnect; the old job will not run silently.")
            self.peer_capabilities = negotiate_transport(pending)
            self.plan = pending

    def command_receipt(self, command_id):
        if not re.fullmatch(r"[0-9a-f]{64}", command_id):
            raise ValueError("Invalid command identity")
        return self.folder / ".commands" / (command_id + ".json")

    def save_receipt(self, command_id, action, phase):
        receipt = self.command_receipt(command_id)
        receipt.parent.mkdir(exist_ok=True)
        temporary = receipt.with_suffix(".tmp")
        temporary.write_text(json.dumps({"commandId": command_id, "action": action, "phase": phase}), encoding="utf-8")
        temporary.replace(receipt)

    def dispatch_command(self, pending):
        if ci(pending, "Key") != ci(self.plan, "Key"):
            raise ValueError("The desktop job does not match this notebook")
        self.peer_capabilities = negotiate_transport(pending)
        command = ci(pending, "CommandId", "")
        if not command or command == self.command_id:
            return False
        receipt = self.command_receipt(command)
        action = ci(pending, "RequestedAction")
        if action not in {"prepare", "calibrate", "analyze", "download", "cancel"}:
            raise ValueError("Unknown MVS command")
        self.command_id = command
        if receipt.exists():
            saved = strict_json(receipt)
            phase = ci(saved, "phase", "failed")
            self.phase = phase if phase in {"calibrated", "complete", "failed", "cancelled", "ready"} else "failed"
            self.message = "Command already accepted; it was not replayed / Команда не запускается повторно"
            self.send()
            return False
        previous_phase = self.phase
        self.plan = pending
        self.phase = {"prepare": "preparing", "calibrate": "calibrating", "analyze": "analyzing", "download": "downloading", "cancel": "cancelling"}[action]
        self.percent = None
        self.message = "Command accepted / Команда принята"
        self.save_receipt(command, action, "accepted")
        # Fail closed: an unacknowledged command never starts computation.
        if not self.send():
            self.phase = "failed"
            self.message = "Acknowledgement failed. Reconnect and explicitly retry from MVS."
            self.save_receipt(command, action, self.phase)
            raise getattr(self, "connection_error", None) or ConnectionError(self.message)
        try:
            if action == "prepare":
                self.prepare_calibration()
                self.message = "Connected; choose a command in MVS / Подключено; выберите команду в MVS"
            elif action == "calibrate":
                self.calibrate()
            elif action == "analyze":
                self.analyze()
            elif action == "download":
                # Finish acknowledgement and the controller BEFORE invoking Colab's
                # asynchronous file transfer; it needs the kernel to become idle.
                self._pending_download = self.download(start_transfer=False)
                self.phase = previous_phase if previous_phase in {"calibrated", "complete", "failed"} else "ready"
                self.message = "ZIP prepared; controller will stop for browser download / ZIP подготовлен; контроллер завершится для скачивания в браузере"
            else:
                self.phase = "cancelled"
                self.message = "Pending command cancelled / Ожидающая команда отменена"
        except RunCancelled:
            self.phase = "cancelled"
            self.percent = None
            self.message = "Process stopped / Процесс остановлен"
        except KeyboardInterrupt:
            self.phase = "cancelled"
            self.percent = None
            self.message = "Notebook cell interrupted / Ячейка остановлена"
            self.save_receipt(command, action, self.phase)
            self.send()
            raise
        except Exception as error:
            self.phase = "failed"
            self.percent = None
            self.message = str(error)[:500]
            print(self.message)
        if self.phase in {"calibrated", "complete"}:
            self.percent = 100
        self.save_receipt(command, action, self.phase)
        if self.command_id != command:  # Cancellation has its own acknowledgement.
            self.save_receipt(self.command_id, "cancel", self.phase)
        self.send(include_files=self.phase in {"calibrated", "complete"})
        self.show_monitor()
        return True

    def serve(self, reconnect_attempts=20):
        """Reconnect transient browser failures; never replay an unacknowledged calculation.

        Bounds apply to consecutive failures, not session lifetime. Revoked codes and
        incompatible contracts stop immediately instead of looping for hours.
        """
        if not self.connection:
            raise RuntimeError("Desktop control needs a connection code")
        if type(reconnect_attempts) is not int or not 1 <= reconnect_attempts <= 120:
            raise ValueError("Invalid reconnect budget")
        self.controls_ready = True
        self._pending_download = None
        failures = 0
        self.show_monitor()
        print("MVS control is ready. Keep this cell running; calculations use the separate MVS window.")
        print("Управление готово. Оставьте эту ячейку работать; расчёты запускаются из отдельного окна MVS.")
        try:
            while True:
                delay = 2
                try:
                    if not self.send():
                        raise getattr(self, "connection_error", None) or ConnectionError("Desktop unavailable")
                    pending = browser_request(self.connection, "request")
                    self.dispatch_command(pending)
                    if self._pending_download is not None:
                        break  # No extra polls or sleeps after a successful ZIP request.
                    failures = 0
                except (ConnectionError, TimeoutError) as error:
                    self.connection_error = error
                    failures += 1
                    if getattr(error, "retryable", True) is False:
                        print(redact_connection(error))
                        print("Exchange stopped: follow the diagnostic above. Saved outputs remain / Обмен остановлен: используйте подсказку выше. Файлы сохранены.")
                        break
                    if failures >= reconnect_attempts:
                        print("Reconnect budget exhausted. Saved files remain. Restore browser local access and rerun this cell; use a fresh code after an MVS restart.")
                        break
                    delay = min(15, 2 ** min(failures, 4))
                    print(f"Connection interrupted; retry {failures}/{reconnect_attempts} in {delay}s / Повтор подключения")
                time.sleep(delay)
        except KeyboardInterrupt:
            print("Controller stopped by user; saved outputs remain / Контроллер остановлен пользователем; результаты сохранены.")
        finally:
            message = ("ZIP prepared. Cell will finish for download; rerun it to resume control / ZIP подготовлен. Ячейка завершится для скачивания; запустите её снова для управления."
                       if self._pending_download is not None else
                       "Controller stopped; rerun the first cell to resume. Saved outputs retained / Контроллер остановлен; запустите первую ячейку снова. Результаты сохранены.")
            finish_notebook_session(self, message)
        if self._pending_download is not None:
            archive = self._pending_download
            self._pending_download = None
            # Last side effect of the cell. No status requests or wait loop after this.
            self.start_browser_download(archive)

    @contextlib.contextmanager
    def phase_lock(self):
        if os.name == "nt":
            import msvcrt
            with open(self.folder / ".run.lock", "a+b") as lock:
                lock.seek(0, os.SEEK_END)
                if lock.tell() == 0:
                    lock.write(b"\0")
                    lock.flush()
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    raise RuntimeError("This MVS job is already running; a second copy was not started.")
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            return
        import fcntl
        with open(self.folder / ".run.lock", "a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("This MVS job is already running; a second copy was not started.")
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def calibrate(self):
        self.refresh()
        if ci(self.plan, "Kind") != "standard":
            print("Prepared. Run the second cell for this additional method.")
            return
        with self.phase_lock():
            if self.state_path.exists():
                self.prepare_calibration()
                print("✓ Calibration already exists for these exact data/settings. It was reused, not run again.")
                self.phase = "calibrated"
                self.send(include_files=True)
                return
            self.phase = "calibrating"
            self.percent = 0
            self.message = "Calibrating / Калибровка"
            self.send()
            args = ["calibrate", "--in", str(self.input), "--out", str(self.state_path.parent)]
            if self.job:
                args += ["--job", str(self.folder / "job.json")]
            else:
                args += ["--repetitions", str(ci(self.plan, "Repetitions")), "--seed", "20260719"]
            args += ci(self.plan, "Arguments", [])
            try:
                self.run_process(cli_command(self.dotnet, self.dll, *args))
                if not self.has_calibration():
                    raise RuntimeError("The saved calibration did not pass identity/format checks")
                self.native_state_check()
                self.phase = "calibrated"
                self.send(include_files=True)
            except (KeyboardInterrupt, RunCancelled):
                self.phase = "cancelled"; self.send(); raise
            except Exception:
                self.phase = "failed"; self.send(); raise
        self.show_monitor()

    def prepare_calibration(self):
        if self.state_path.exists():
            # This first verifies LF/CRLF legacy integrity, data, settings and depth.
            # It does not blindly recalculate a failed checksum or repeat calibration.
            self.native_state_check()
            if not self.has_calibration():
                raise RuntimeError("The verified calibration does not match this job")
            self.phase = "calibrated"
        else:
            self.phase = "ready"

    def native_state_check(self):
        args = ["state-check", "--calibration", str(self.state_path), "--in", str(self.input), "--normalize",
                "--repetitions", str(ci(self.plan, "Repetitions"))]
        if (self.folder / "job.json").exists():
            args += ["--job", str(self.folder / "job.json")]
        expected = ci(self.plan, "SettingsHash", "")
        if expected:
            args += ["--settings-hash", expected]
        self.run_process(cli_command(self.dotnet, self.dll, *args))

    def analyze(self):
        self.refresh()
        kind = ci(self.plan, "Kind")
        folder = self.folder / ("analysis" if kind == "standard" else kind)
        with self.phase_lock():
            completed = find_run_folder(folder)
            if completed:
                validate_manifest(completed, ci(self.plan, "DatasetHash") if self.input else None,
                                  ci(self.plan, "SettingsHash") if kind == "standard" else None)
                receipt = folder / "completion.json"
                code = ci(strict_json(receipt), "exitCode") if receipt.exists() else None
                print("✓ Saved outputs already exist; they were not overwritten.")
                self.phase = "complete" if code == 0 or kind == "standard" else "failed"
                if self.phase == "failed":
                    print("This is a diagnostic report, or its completion status is unconfirmed. It is not a successful validation.")
                self.send(include_files=True); return
            if kind == "standard" and not self.has_calibration():
                raise RuntimeError("Calibrate in the MVS window first, or run the first cell in manual mode")
            self.phase = "analyzing" if kind == "standard" else "running"
            self.percent = None
            self.message = "Analyzing / Анализ"
            self.send()
            if kind == "standard":
                if not self.has_calibration():
                    raise RuntimeError("Run the calibration cell first, or upload a matching completed calibration")
                args = ["analyze", "--in", str(self.input), "--calibration", str(self.state_path.parent), "--out", str(folder)] + ci(self.plan, "Arguments", [])
                if self.job:
                    args += ["--job", str(self.folder / "job.json")]
            else:
                args = [kind, "--out", str(folder)] + ci(self.plan, "Arguments", [])
                if self.input:
                    args += ["--in", str(self.input)]
                    profile = self.folder / "import_profile.json"
                    if profile.exists():
                        args += ["--import-profile", str(profile)]
            try:
                code = self.run_process(cli_command(self.dotnet, self.dll, *args), allow_diagnostic=kind != "standard")
                saved = find_run_folder(folder)
                if not saved:
                    raise RuntimeError("No completed manifest was produced; partial output is not success")
                validate_manifest(saved, ci(self.plan, "DatasetHash") if self.input else None,
                                  ci(self.plan, "SettingsHash") if kind == "standard" else None)
                (folder / "completion.json").write_text(json.dumps({"exitCode": code, "key": ci(self.plan, "Key")}))
                self.phase = "complete" if code == 0 else "failed"
                self.send(include_files=True)
            except (KeyboardInterrupt, RunCancelled):
                self.phase = "cancelled"; self.send(); raise
            except Exception:
                self.phase = "failed"; self.send(); raise
        self.show_monitor()

    def monitor_html(self):
        labels = {"preparing": "Подготовка / Preparing", "ready": "Готов к командам / Ready",
                  "calibrating": "Калибровка / Calibrating", "analyzing": "Анализ / Analyzing",
                  "running": "Расчёт / Running", "calibrated": "Калибровка готова / Calibrated",
                  "complete": "Результаты готовы / Complete", "failed": "Ошибка / Failed",
                  "cancelled": "Остановлено / Cancelled", "downloading": "Скачивание / Downloading",
                  "cancelling": "Остановка / Stopping", "offline": "Нет подключения / Disconnected"}
        percent = self.percent
        progress = ('<progress max="100" value="' + str(percent) + '" aria-label="Progress"></progress>'
                    if percent is not None else ('<progress aria-label="Waiting for progress"></progress>'
                        if self.phase in {"preparing", "calibrating", "analyzing", "running", "downloading", "cancelling"}
                        else '<progress max="100" value="0" aria-label="No active calculation"></progress>'))
        number = str(percent) + "%" if percent is not None else "—"
        return """<style>
        .mvs-panel{font:16px/1.5 system-ui,-apple-system,sans-serif;color:#242424;background:#fff;border:1px solid #ddd;border-radius:10px;padding:24px;max-width:780px;box-sizing:border-box}
        .mvs-panel *{box-sizing:border-box}.mvs-panel h3{font-size:22px;line-height:1.3;margin:0 0 8px}.mvs-panel p{margin:8px 0;overflow-wrap:anywhere}
        .mvs-panel .meta{font-size:14px;color:#616161}.mvs-panel .state{display:flex;gap:16px;justify-content:space-between;margin:24px 0 8px}
        .mvs-panel progress{width:100%;height:12px;accent-color:#0f6cbd}.mvs-panel .hint{padding:12px 16px;background:#e8f2fc;border-radius:8px;margin-top:20px}
        @media(prefers-color-scheme:dark){.mvs-panel{color:#f5f5f5;background:#2b2b2b;border-color:#525252}.mvs-panel .meta{color:#bebebe}.mvs-panel .hint{background:#1f4a6c}}
        @media(prefers-reduced-motion:reduce){.mvs-panel progress{animation:none}}
        </style><section class="mvs-panel" aria-label="MVS Colab control">
        <h3>MVS · Google Colab</h3><p class="meta">RUNTIME</p>
        <div class="state"><strong>PHASE</strong><span>NUMBER</span></div>PROGRESS
        <p>MESSAGE</p><p class="hint">Калибровать → Анализировать → Скачать результаты<br>Используйте отдельное окно Google Colab в MVS.</p>
        <p class="meta">Первая ячейка ожидает команды. Её работа сама по себе не означает, что идёт расчёт. Выбор CPU/GPU: меню Colab «Среда выполнения» → «Сменить среду выполнения».</p>
        </section>""".replace("RUNTIME", html.escape(self.runtime_label)).replace("PHASE", html.escape(labels.get(self.phase, self.phase))).replace("NUMBER", number).replace("PROGRESS", progress).replace("MESSAGE", html.escape(self.message or "Оставьте эту вкладку и MVS открытыми / Keep this tab and MVS open"))

    def show_monitor(self):
        try:
            from IPython.display import HTML, display
            if self._monitor is None:
                self._monitor = display(HTML(self.monitor_html()), display_id=True)
            else:
                self._monitor.update(HTML(self.monitor_html()))
        except ImportError:
            pass

    def download(self, *, start_transfer=True):
        allowed = ["calibration", "analysis", "variance", "melsm", "estimation", "benchmark"]
        archive = self.root / ("MVS_results_" + ci(self.plan, "Key")[:12] + ".zip")
        count = 0
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for name in allowed:
                original = self.folder / name
                if name == "calibration":
                    if not self.state_path.exists():
                        continue
                    self.native_state_check()
                    if not self.has_calibration():
                        raise RuntimeError("Calibration failed validation; it was not packaged")
                    directory = original
                else:
                    directory = find_run_folder(original)
                    if directory is None:
                        continue  # Never label partial output as downloadable results.
                    validate_manifest(directory, ci(self.plan, "DatasetHash") if self.input else None,
                                      ci(self.plan, "SettingsHash") if name == "analysis" else None)
                for path in directory.rglob("*"):
                    if path.is_file() and path.suffix != ".tmp":
                        z.write(path, name + "/" + path.relative_to(directory).as_posix()); count += 1
                receipt = original / "completion.json"
                if receipt.exists() and directory != original:
                    z.write(receipt, name + "/completion.json")
            z.writestr("README.txt", "MVS outputs. Calibration belongs to exact data/settings. Numerical diagnostics are not independent validation. Input data, connection tokens and source files are not included.\n")
        if count == 0:
            archive.unlink(missing_ok=True)
            raise RuntimeError("No outputs exist yet. Run the preceding cells first.")
        self.send(include_files=True)
        if start_transfer:
            self.start_browser_download(archive)
        return archive

    @staticmethod
    def start_browser_download(archive):
        # Colab does not acknowledge that the browser saved bytes to the user's disk.
        # Retain the archive and offer the Files pane even if the download is blocked.
        print("ZIP ready / ZIP готов:", archive)
        print("The cell will finish now. If the browser download does not start, use Colab's Files pane → mvs-work → the ZIP → Download. / Ячейка сейчас завершится. Если скачивание не началось: панель «Файлы» Colab → mvs-work → ZIP → «Скачать».")
        print("For more MVS commands, rerun the first cell. / Для следующих команд MVS снова запустите первую ячейку.")
        try:
            from google.colab import files
            files.download(str(archive))
        except Exception as error:
            print("Browser transfer could not be started; the ZIP remains available in Files / Не удалось запустить скачивание; ZIP сохранён в панели «Файлы»: " + redact_connection(error))
