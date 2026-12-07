"""Run a local two-device integration test with the bundled Syncthing binary."""

from __future__ import annotations

import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import psutil
import win32gui
import win32process

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync_support as sync  # noqa: E402


def available_port() -> int:
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def wait_for(predicate, seconds: int = 45) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.25)
    raise TimeoutError("The two private test devices did not converge")


def api(home: Path, route: str) -> None:
    root = ET.parse(home / "config.xml").getroot()
    request = urllib.request.Request(
        "http://" + root.findtext("gui/address") + route,
        headers={"X-API-Key": root.findtext("gui/apikey")}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=10):
        pass


def visible_windows(process_ids: set[int]) -> list[int]:
    found: list[int] = []

    def inspect(handle: int, _unused: object) -> None:
        if win32gui.IsWindowVisible(handle):
            _thread, pid = win32process.GetWindowThreadProcessId(handle)
            if pid in process_ids:
                found.append(handle)

    win32gui.EnumWindows(inspect, None)
    return found


def run() -> None:
    exe = Path(__file__).resolve().parents[1] / "build" / "syncthing" / "syncthing.exe"
    if not exe.is_file():
        raise FileNotFoundError("Build the pinned Syncthing binary first")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        devices = []
        for name in ("sender", "receiver"):
            home = root / name / "home"
            with patch.object(sync, "SYNCTHING_EXE", exe), patch.object(sync, "SYNCTHING_HOME", home):
                identity = sync.initialize_home()
            devices.append({"name": name, "home": home, "id": identity,
                            "gui": available_port(), "listen": available_port()})
        for device, peer in ((devices[0], devices[1]), (devices[1], devices[0])):
            shared = root / device["name"] / "shared"
            with patch.object(sync, "SYNCTHING_HOME", device["home"]), \
                    patch.object(sync, "_new_gui_port", return_value=device["gui"]):
                sync._configure_xml(device["name"], shared, peer["id"], "wxtext-e2e", device["id"])
            path = device["home"] / "config.xml"
            tree = ET.parse(path)
            xml = tree.getroot()
            xml.find("options/listenAddress").text = f'tcp://127.0.0.1:{device["listen"]}'
            xml.find(f'./device[@id="{peer["id"]}"]/address').text = f'tcp://127.0.0.1:{peer["listen"]}'
            for option in ("globalAnnounceEnabled", "localAnnounceEnabled", "relaysEnabled", "natEnabled"):
                xml.find("options/" + option).text = "false"
            tree.write(path, encoding="utf-8", xml_declaration=True)

        data = root / "data"
        account = data / "wxid_test_aaaa"
        source = account / "business" / "xweb" / "file"
        source.mkdir(parents=True)
        (account / "db_storage").mkdir()
        chat = source / "chat.txt"
        chat.write_text("one", encoding="utf-8")
        sender_config = {"role": "sender", "folder": str(root / "sender" / "shared"),
                         "source_id": "0123456789abcdef", "folder_id": "wxtext-e2e"}
        assert sync.stage_txt(data, sender_config) == 1
        processes = []

        def start(device: dict) -> subprocess.Popen:
            process = subprocess.Popen(
                [str(exe), "serve", "--home", str(device["home"]), "--no-console", "--no-browser",
                 "--no-upgrade", "--log-file", str(root / device["name"] / "syncthing.log")],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            processes.append(process)
            return process

        def stop(device: dict) -> None:
            try:
                api(device["home"], "/rest/system/shutdown")
            except Exception:
                pass
            for process in psutil.process_iter(["exe", "cmdline"]):
                try:
                    if (process.info["exe"] and Path(process.info["exe"]) == exe and
                            str(device["home"]) in " ".join(process.info["cmdline"] or [])):
                        process.terminate()
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    pass

        try:
            for device in devices:
                start(device)
            target = root / "receiver" / "shared" / sender_config["source_id"] / account.name / "chat.txt"
            wait_for(lambda: target.is_file() and target.read_text(encoding="utf-8") == "one")
            owned = set()
            for process in psutil.process_iter(["exe", "cmdline"]):
                try:
                    if (process.info["exe"] and Path(process.info["exe"]) == exe and
                            any(str(device["home"]) in " ".join(process.info["cmdline"] or [])
                                for device in devices)):
                        owned.add(process.pid)
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    pass
            assert not visible_windows(owned), "Syncthing opened a visible window"
            chat.write_text("one\ntwo", encoding="utf-8")
            assert sync.stage_txt(data, sender_config) == 1
            with patch.object(sync, "SYNCTHING_HOME", devices[0]["home"]):
                sync.trigger_scan(sender_config)
            wait_for(lambda: target.read_text(encoding="utf-8") == "one\ntwo")
            assert any(path.is_file() for path in (root / "receiver" / "shared" / ".stversions").rglob("*chat*"))
            stop(devices[1])
            chat.write_text("one\ntwo\nthree", encoding="utf-8")
            assert sync.stage_txt(data, sender_config) == 1
            with patch.object(sync, "SYNCTHING_HOME", devices[0]["home"]):
                sync.trigger_scan(sender_config)
            start(devices[1])
            wait_for(lambda: target.read_text(encoding="utf-8") == "one\ntwo\nthree")
            chat.unlink()
            assert sync.stage_txt(data, sender_config) == 0
            assert target.read_text(encoding="utf-8") == "one\ntwo\nthree"
            print("two_device_sync_ok; versions_retained; offline_catchup_ok; deletion_not_propagated")
        except Exception:
            for device in devices:
                logfile = root / device["name"] / "syncthing.log"
                if logfile.is_file():
                    print(device["name"] + " log tail:\n" + logfile.read_text(errors="replace")[-2500:])
            raise
        finally:
            for device in devices:
                stop(device)
            for process in processes:
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
            time.sleep(1)


if __name__ == "__main__":
    run()
