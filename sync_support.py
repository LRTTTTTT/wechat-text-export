"""Opt-in, one-way TXT staging and private Syncthing configuration."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import win32crypt
import win32api
import win32con
import win32security
import ntsecuritycon


LOCAL_ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WeChatTextExport"
CONFIG_PATH = LOCAL_ROOT / "sync.json"
STATE_PATH = LOCAL_ROOT / "sync-state.json"
SYNCTHING_ROOT = LOCAL_ROOT / "syncthing"
SYNCTHING_EXE = SYNCTHING_ROOT / "bin" / "syncthing.exe"
SYNCTHING_HOME = SYNCTHING_ROOT / "home"
SYNCTHING_LOG = LOCAL_ROOT / "syncthing.log"
TASK_NAME = "WeChatTextExportSync"
DEVICE_ID = re.compile(r"[A-Z2-7]{7}(?:-[A-Z2-7]{7}){7}\Z")
FOLDER_ID = re.compile(r"[a-z0-9][a-z0-9-]{5,63}\Z")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending")
    try:
        with pending.open("w", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def load_config() -> dict | None:
    try:
        value = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if value.get("role") in ("sender", "receiver") and isinstance(value.get("folder"), str):
            return value
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
        return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except FileNotFoundError:
        return False


def validate_folder(folder: Path) -> Path:
    folder = folder.expanduser().absolute()
    if folder == Path(folder.anchor) or not folder.is_absolute():
        raise ValueError("Select a dedicated sync folder")
    if folder == LOCAL_ROOT or LOCAL_ROOT in folder.parents:
        raise ValueError("Sync data must remain outside the application directory")
    for path in (folder, *folder.parents):
        if path.exists() and _is_link(path):
            raise ValueError("Sync path contains a link")
    return folder.resolve(strict=False)


def protect_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    user_sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    admins_sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
    system_sid = win32security.CreateWellKnownSid(win32security.WinLocalSystemSid, None)
    acl = win32security.ACL()
    inherit = win32con.OBJECT_INHERIT_ACE | win32con.CONTAINER_INHERIT_ACE
    for sid in (user_sid, admins_sid, system_sid):
        acl.AddAccessAllowedAceEx(win32security.ACL_REVISION_DS, inherit, ntsecuritycon.FILE_ALL_ACCESS, sid)
    descriptor = win32security.GetFileSecurity(str(folder), win32security.DACL_SECURITY_INFORMATION)
    descriptor.SetSecurityDescriptorDacl(True, acl, False)
    win32security.SetFileSecurity(str(folder),
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        descriptor)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def stage_txt(data_root: Path, config: dict) -> int:
    """Copy changed TXT only. Never propagate source deletions."""
    if config.get("role") != "sender":
        return 0
    root = data_root.resolve()
    destination = validate_folder(Path(config["folder"]))
    if destination == root or root in destination.parents or destination in root.parents:
        raise ValueError("Sync folder must be separate from Weixin data")
    source_id = config.get("source_id", "")
    if not re.fullmatch(r"[0-9a-f]{16}", source_id):
        raise ValueError("Invalid source identifier")
    destination.mkdir(parents=True, exist_ok=True)
    copied = 0
    for account in sorted(root.iterdir()):
        if not account.is_dir() or _is_link(account) or not (account / "db_storage").is_dir():
            continue
        source = account / "business" / "xweb" / "file"
        if not source.is_dir() or any(_is_link(p) for p in (account / "business", account / "business" / "xweb", source)):
            continue
        account_dest = destination / source_id / account.name
        if _is_link(account_dest.parent) or _is_link(account_dest):
            raise ValueError("Sync destination contains a link")
        for item in sorted(source.glob("*.txt")):
            if not item.is_file() or _is_link(item):
                continue
            target = account_dest / item.name
            if target.is_file() and not _is_link(target) and _digest(item) == _digest(target):
                continue
            account_dest.mkdir(parents=True, exist_ok=True)
            pending = target.with_name(target.name + ".pending")
            try:
                with item.open("rb") as incoming, pending.open("wb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                os.replace(pending, target)
                copied += 1
            finally:
                pending.unlink(missing_ok=True)
    return copied


def stage_due(now: dt.datetime, previous: dt.datetime | None, resumed: bool, last_date: str) -> bool:
    if resumed or last_date == now.date().isoformat() or previous is None:
        return False
    return previous.date() == now.date() and previous.hour < 2 and now.hour >= 2


def stage_daily(data_root: Path, now: dt.datetime, previous: dt.datetime | None, resumed: bool) -> bool:
    config = load_config()
    if not config or config["role"] != "sender":
        return False
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not stage_due(now, previous, resumed, state.get("last_date", "")):
        return False
    copied = stage_txt(data_root, config)
    if copied:
        trigger_scan(config)
    _atomic_json(STATE_PATH, {"last_date": now.date().isoformat()})
    return True


def trigger_scan(config: dict) -> None:
    """Tell the private local instance to scan changed staged files now."""
    if not config.get("folder_id"):
        return
    root = ET.parse(SYNCTHING_HOME / "config.xml").getroot()
    address = root.findtext("gui/address", "")
    api_key = root.findtext("gui/apikey", "")
    if not address.startswith("127.0.0.1:") or not api_key:
        raise ValueError("Private Syncthing API is unavailable")
    folder = urllib.parse.quote(config["folder_id"], safe="")
    request = urllib.request.Request(
        f"http://{address}/rest/db/scan?folder={folder}",
        headers={"X-API-Key": api_key}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        if response.status != 200:
            raise RuntimeError("Private Syncthing scan failed")


def _run_syncthing(*args: str, input_text: str | None = None) -> str:
    if not SYNCTHING_EXE.is_file():
        raise FileNotFoundError("Bundled Syncthing is not installed")
    result = subprocess.run(
        [str(SYNCTHING_EXE), *args], input=input_text, text=True, capture_output=True,
        timeout=60, creationflags=CREATE_NO_WINDOW, check=False,
    )
    if result.returncode:
        raise RuntimeError("Syncthing command failed")
    return result.stdout.strip()


def _new_gui_port() -> int:
    for port in range(18384, 18484):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError("No local management port is available")


def initialize_home() -> str:
    """Generate a private identity and authenticated localhost GUI."""
    config_xml = SYNCTHING_HOME / "config.xml"
    if not config_xml.is_file():
        SYNCTHING_HOME.mkdir(parents=True, exist_ok=True)
        password = secrets.token_urlsafe(32)
        _run_syncthing("generate", "--home", str(SYNCTHING_HOME), "--gui-user=local-admin",
                       "--gui-password=-", input_text=password + "\n")
        encrypted = win32crypt.CryptProtectData(password.encode("utf-8"), None, None, None, None, 0)
        (SYNCTHING_HOME / "gui-password.dpapi").write_bytes(encrypted)
    device_id = _run_syncthing("device-id", "--home", str(SYNCTHING_HOME))
    if not DEVICE_ID.fullmatch(device_id):
        raise ValueError("Generated device ID is invalid")
    return device_id


def _ensure_peer(root: ET.Element, peer_id: str) -> None:
    if not peer_id:
        return
    if not DEVICE_ID.fullmatch(peer_id):
        raise ValueError("Invalid peer device ID")
    if any(node.get("id") == peer_id for node in root.findall("device")):
        return
    template = root.find("./defaults/device")
    if template is None:
        raise ValueError("Unsupported Syncthing configuration")
    device = copy.deepcopy(template)
    device.set("id", peer_id)
    device.set("name", "Paired computer")
    root.insert(0, device)


def _configure_xml(role: str, folder: Path, peer_id: str, folder_id: str, own_id: str) -> None:
    path = SYNCTHING_HOME / "config.xml"
    tree = ET.parse(path)
    root = tree.getroot()
    gui = root.find("gui")
    options = root.find("options")
    template = root.find("./defaults/folder")
    if gui is None or options is None or template is None:
        raise ValueError("Unsupported Syncthing configuration")
    address = gui.find("address")
    if address is None:
        raise ValueError("Syncthing GUI has no address")
    if not address.text or not address.text.startswith("127.0.0.1:") or address.text == "127.0.0.1:8384":
        address.text = f"127.0.0.1:{_new_gui_port()}"
    for tag, value in (("startBrowser", "false"), ("autoUpgradeIntervalH", "0"),
                       ("crashReportingEnabled", "false"), ("urAccepted", "-1")):
        node = options.find(tag)
        if node is not None:
            node.text = value
    for old in root.findall("folder"):
        root.remove(old)
    if folder_id:
        _ensure_peer(root, peer_id)
        node = copy.deepcopy(template)
        node.set("id", folder_id)
        node.set("label", "TXT archive")
        node.set("path", str(folder))
        node.set("type", "sendonly" if role == "sender" else "receiveonly")
        for child in node.findall("device"):
            node.remove(child)
        for device_id in (own_id, peer_id):
            if device_id:
                ET.SubElement(node, "device", {"id": device_id})
        versioning = node.find("versioning")
        if versioning is not None and role == "receiver":
            versioning.set("type", "simple")
            ET.SubElement(versioning, "param", {"key": "cleanoutDays", "val": "0"})
            ET.SubElement(versioning, "param", {"key": "keep", "val": "2147483647"})
        root.insert(0, node)
    pending = path.with_suffix(".pending")
    try:
        tree.write(pending, encoding="utf-8", xml_declaration=True)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def _task_script(action: str) -> None:
    helper = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "sync_task.ps1"
    if not helper.is_file():
        helper = Path(sys.executable).resolve().parent / "sync_task.ps1"
    if not helper.is_file():
        raise FileNotFoundError("Sync task helper is missing")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
         "-ExecutionPolicy", "Bypass", "-File", str(helper), "-Action", action],
        capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW, check=False,
    )
    if result.returncode:
        raise RuntimeError("Could not update the private Syncthing task")


def configure(role: str, folder_text: str, peer_code: str = "", data_root: Path | None = None) -> str:
    if role not in ("sender", "receiver"):
        raise ValueError("Choose sender or receiver")
    if not folder_text.strip():
        raise ValueError("Choose a sync folder")
    folder = validate_folder(Path(folder_text))
    if data_root is not None:
        root = data_root.resolve()
        if folder == root or root in folder.parents or folder in root.parents:
            raise ValueError("Sync folder must be separate from Weixin data")
    peer_code = peer_code.strip().upper()
    previous = load_config() or {}
    if folder.is_dir() and any(folder.iterdir()) and previous.get("folder") != str(folder):
        raise ValueError("Choose a new or empty dedicated sync folder")
    own_id = initialize_home()
    peer_id = ""
    folder_id = previous.get("folder_id", "") if previous.get("role") == role else ""
    if peer_code:
        parts = peer_code.split("|")
        peer_id = parts[0]
        if not DEVICE_ID.fullmatch(peer_id) or peer_id == own_id:
            raise ValueError("Peer device ID is invalid")
        if role == "receiver":
            if len(parts) != 2 or not FOLDER_ID.fullmatch(parts[1].lower()):
                raise ValueError("Receiver needs the sender's full pairing code")
            folder_id = parts[1].lower()
        elif len(parts) != 1:
            raise ValueError("Sender needs the receiver's device ID only")
    elif previous.get("role") == role:
        peer_id = previous.get("peer_id", "")
    if role == "sender" and not folder_id:
        folder_id = "wxtext-" + secrets.token_hex(8)
    xml_path = SYNCTHING_HOME / "config.xml"
    old_xml = xml_path.read_bytes()
    old_config = CONFIG_PATH.read_bytes() if CONFIG_PATH.is_file() else None
    _task_script("Stop")
    try:
        _configure_xml(role, folder, peer_id, folder_id, own_id)
        config = {
            "role": role, "folder": str(folder), "folder_id": folder_id,
            "peer_id": peer_id, "source_id": previous.get("source_id") or secrets.token_hex(8),
        }
        _atomic_json(CONFIG_PATH, config)
        protect_folder(folder)
        copied = stage_txt(data_root, config) if role == "sender" and data_root is not None else 0
        _task_script("Install")
        if copied:
            trigger_scan(config)
    except Exception:
        xml_path.write_bytes(old_xml)
        if old_config is None:
            CONFIG_PATH.unlink(missing_ok=True)
        else:
            CONFIG_PATH.write_bytes(old_config)
            try:
                _task_script("Install")
            except Exception:
                pass
        raise
    return own_id + "|" + folder_id if role == "sender" else own_id
