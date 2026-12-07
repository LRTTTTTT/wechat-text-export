import datetime as dt
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import sync_support as sync


class SyncTests(unittest.TestCase):
    def test_configuration_rejects_nonempty_unowned_folder_before_changing_acl(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "existing"
            folder.mkdir()
            (folder / "unrelated.txt").write_text("keep", encoding="utf-8")
            with patch.object(sync, "load_config", return_value=None), \
                    patch.object(sync, "initialize_home") as initialize:
                with self.assertRaisesRegex(ValueError, "dedicated sync folder"):
                    sync.configure("sender", str(folder))
                initialize.assert_not_called()
            self.assertEqual((folder / "unrelated.txt").read_text(encoding="utf-8"), "keep")

    def test_only_changed_txt_is_staged_and_source_deletion_does_not_propagate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / "xwechat_files"
            output = data / "wxid_example_aaaa" / "business" / "xweb" / "file"
            (data / "wxid_example_aaaa" / "db_storage").mkdir(parents=True)
            output.mkdir(parents=True)
            chat = output / "聊天.txt"
            chat.write_text("第一条", encoding="utf-8")
            (output / "_index.sqlite").write_bytes(b"index")
            (output / "_state").mkdir()
            (output / "_state" / "key.json").write_text("secret", encoding="utf-8")
            old = data / "txt_chat" / "old.txt"
            old.parent.mkdir()
            old.write_text("旧位置", encoding="utf-8")
            cfg = {"role": "sender", "folder": str(base / "staging"), "source_id": "0123456789abcdef"}
            target = base / "staging" / cfg["source_id"] / "wxid_example_aaaa" / "聊天.txt"
            self.assertEqual(sync.stage_txt(data, cfg), 1)
            self.assertEqual(sync.stage_txt(data, cfg), 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "第一条")
            chat.write_text("第一条\n第二条", encoding="utf-8")
            self.assertEqual(sync.stage_txt(data, cfg), 1)
            chat.unlink()
            self.assertEqual(sync.stage_txt(data, cfg), 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "第一条\n第二条")
            self.assertEqual(old.read_text(encoding="utf-8"), "旧位置")
            self.assertEqual([p.name for p in target.parent.iterdir()], ["聊天.txt"])

    def test_daily_window_and_missed_sleep(self):
        date = dt.datetime(2026, 12, 7)
        self.assertFalse(sync.stage_due(date.replace(hour=1, minute=59), None, False, ""))
        self.assertFalse(sync.stage_due(date.replace(hour=2, minute=1), None, False, ""))
        self.assertTrue(sync.stage_due(date.replace(hour=2, minute=1), date.replace(hour=1, minute=59), False, ""))
        self.assertFalse(sync.stage_due(date.replace(hour=2, minute=1), None, True, ""))
        self.assertFalse(sync.stage_due(date.replace(hour=2, minute=1), None, False, "2026-12-07"))
        self.assertFalse(sync.stage_due(date.replace(hour=3), None, False, ""))
        self.assertTrue(sync.stage_due(date.replace(hour=3), date.replace(hour=1, minute=59), False, ""))
        self.assertFalse(sync.stage_due(date.replace(hour=3), date.replace(hour=1, minute=59), True, ""))

    def test_private_one_way_syncthing_folder_and_unbounded_version_retention(self):
        own = "AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA"
        peer = "BBBBBBB-BBBBBBB-BBBBBBB-BBBBBBB-BBBBBBB-BBBBBBB-BBBBBBB-BBBBBBB"
        xml = ("<configuration><device id='" + own + "'/><gui><address>127.0.0.1:8384</address></gui>"
               "<options><startBrowser>true</startBrowser><autoUpgradeIntervalH>12</autoUpgradeIntervalH>"
               "<crashReportingEnabled>true</crashReportingEnabled></options><defaults><device id=''/>"
               "<folder><device id=''/><versioning/></folder></defaults></configuration>")
        with tempfile.TemporaryDirectory() as tmp, patch.object(sync, "SYNCTHING_HOME", Path(tmp)), \
                patch.object(sync, "_new_gui_port", return_value=18384):
            (Path(tmp) / "config.xml").write_text(xml, encoding="utf-8")
            sync._configure_xml("receiver", Path(tmp) / "received", peer, "wxtext-12345678", own)
            root = ET.parse(Path(tmp) / "config.xml").getroot()
            folder = root.find("folder")
            self.assertEqual(folder.get("type"), "receiveonly")
            self.assertEqual({x.get("id") for x in folder.findall("device")}, {own, peer})
            self.assertEqual(folder.find("versioning").get("type"), "simple")
            self.assertEqual({x.get("key"): x.get("val") for x in folder.find("versioning").findall("param")},
                             {"cleanoutDays": "0", "keep": "2147483647"})
            self.assertEqual(root.find("gui/address").text, "127.0.0.1:18384")
            self.assertEqual(root.find("options/startBrowser").text, "false")


if __name__ == "__main__":
    unittest.main()
