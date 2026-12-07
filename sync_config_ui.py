"""Explicit, user-launched pairing window. The background never imports Tk."""

from __future__ import annotations

import tkinter as tk
import datetime as dt
from pathlib import Path
from tkinter import filedialog, ttk

import sync_support


def run(data_root: Path | None) -> int:
    existing = sync_support.load_config() or {}
    window = tk.Tk()
    window.title("文字聊天同步配置")
    window.resizable(False, False)
    frame = ttk.Frame(window, padding=18)
    frame.grid(sticky="nsew")

    role = tk.StringVar(value=existing.get("role", "receiver"))
    folder = tk.StringVar(value=existing.get("folder", str(Path.home() / "Documents" / "WeChatTextSync")))
    peer = tk.StringVar(value="")
    own_code = tk.StringVar(value="")
    status = tk.StringVar(value="仅在这里手动配置；后台运行不会打开此窗口。")

    ttk.Label(frame, text="本机角色").grid(row=0, column=0, sticky="w")
    ttk.Radiobutton(frame, text="发送端：导出并发送 TXT", variable=role, value="sender").grid(row=1, column=0, columnspan=3, sticky="w")
    ttk.Radiobutton(frame, text="接收端：接收另一台电脑的 TXT", variable=role, value="receiver").grid(row=2, column=0, columnspan=3, sticky="w")
    ttk.Label(frame, text="独立同步目录（不得选微信目录）").grid(row=3, column=0, columnspan=3, sticky="w", pady=(12, 0))
    ttk.Entry(frame, textvariable=folder, width=62).grid(row=4, column=0, columnspan=2, sticky="ew")

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=folder.get(), title="选择同步目录")
        if chosen:
            folder.set(chosen)

    ttk.Button(frame, text="选择", command=browse).grid(row=4, column=2, padx=(8, 0))
    ttk.Label(frame, text="对方代码：接收端填发送端的完整代码；发送端填接收端的设备 ID").grid(
        row=5, column=0, columnspan=3, sticky="w", pady=(12, 0))
    ttk.Entry(frame, textvariable=peer, width=70).grid(row=6, column=0, columnspan=3, sticky="ew")
    ttk.Label(frame, text="本机代码（保存后复制给另一台电脑）").grid(row=7, column=0, columnspan=3, sticky="w", pady=(12, 0))
    ttk.Entry(frame, textvariable=own_code, width=70, state="readonly").grid(row=8, column=0, columnspan=3, sticky="ew")

    def save() -> None:
        try:
            code = sync_support.configure(role.get(), folder.get(), peer.get(), data_root)
            own_code.set(code)
            window.clipboard_clear()
            window.clipboard_append(code)
            status.set("已保存并复制本机代码。另一台电脑离线时，联机后会自动补传。")
        except Exception as exc:
            status.set("配置未完成：" + type(exc).__name__ + "。请检查目录和代码后重试。")
            try:
                sync_support.LOCAL_ROOT.mkdir(parents=True, exist_ok=True)
                with (sync_support.LOCAL_ROOT / "install.log").open("a", encoding="utf-8") as output:
                    output.write(dt.datetime.now().isoformat(timespec="seconds") +
                                 " sync_config_failed error=" + type(exc).__name__ + "\n")
            except OSError:
                pass

    ttk.Button(frame, text="保存配置并启动同步", command=save).grid(row=9, column=0, sticky="w", pady=(16, 0))
    ttk.Button(frame, text="关闭", command=window.destroy).grid(row=9, column=2, sticky="e", pady=(16, 0))
    ttk.Label(frame, textvariable=status, wraplength=560).grid(row=10, column=0, columnspan=3, sticky="w", pady=(10, 0))
    window.mainloop()
    return 0
