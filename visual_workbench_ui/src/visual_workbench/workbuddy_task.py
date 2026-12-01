"""Pass a single performance task to the installed WorkBuddy and read its result."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from .performance_draft import parse_answer_text


def installed_workbuddy() -> Path | None:
    if sys.platform == "darwin":
        for name in ("WorkBuddy", "WorkBuddy AI"):
            executable = Path(f"/Applications/{name}.app/Contents/MacOS/Electron")
            if executable.is_file():
                return executable
    if os.name != "nt":
        return None
    import winreg

    for scheme in ("workbuddy", "workbuddy-ai"):
        keys = (
            (winreg.HKEY_CURRENT_USER, rf"Software\Classes\{scheme}\shell\open\command"),
            (winreg.HKEY_CLASSES_ROOT, rf"{scheme}\shell\open\command"),
        )
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path) as key:
                    command, _ = winreg.QueryValueEx(key, None)
            except OSError:
                continue
            if not isinstance(command, str):
                continue
            match = re.match(r'^\s*(?:"([^"]+\.exe)"|([^"]+?\.exe)(?:\s|$))', command, re.IGNORECASE)
            if match is None:
                continue
            executable = Path(os.path.expandvars(match[1] or match[2]))
            if executable.name.casefold() in {"workbuddy.exe", "workbuddyai.exe"} and executable.is_file():
                return executable
    return None


class WorkBuddyTask:
    def __init__(self, messages: list[dict]):
        self._directory = tempfile.TemporaryDirectory(prefix="绩效-WorkBuddy-", ignore_cleanup_errors=True)
        self.folder = Path(self._directory.name)
        self.result_path = self.folder / "结果.json"
        self._last_result_stamp: tuple[int, int] | None = None
        try:
            self._prepare(messages)
        except (OSError, ValueError):
            self.close()
            raise

    def _prepare(self, messages: list[dict]):
        request = {"要求": messages[0]["content"]}
        content = messages[1]["content"]
        if isinstance(content, str):
            request["资料"] = json.loads(content)
        else:
            request["要求"] += content[0]["text"]
            picture = self.folder / "计划截图.png"
            _, encoded = content[1]["image_url"]["url"].split(",", 1)
            picture.write_bytes(base64.b64decode(encoded, validate=True))
            request["截图文件"] = picture.name
        task_path = self.folder / "任务.json"
        task_path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
        self.prompt = (
            f'请处理这次月度绩效任务。读取 "{task_path}"，按里面的「要求」处理资料。'
            "如果任务内有截图文件，请查看同目录的截图。只使用这个临时文件夹中的资料。"
            f'按指定结构将最终 JSON（UTF-8，不带 Markdown）写到 "{self.result_path}"。'
            "写完后告诉我已生成结果即可。"
        )

    def read_result(self) -> dict | None:
        try:
            stat = self.result_path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stat.st_size == 0 or stamp == self._last_result_stamp:
                return None
            if stat.st_size > 2 * 1024 * 1024:
                self._last_result_stamp = stamp
                raise ValueError("WorkBuddy 的结果文件过大，请让它只写入任务要求的 JSON。")
            text = self.result_path.read_text(encoding="utf-8-sig")
        except OSError:
            return None
        except UnicodeError:
            self._last_result_stamp = stamp
            raise ValueError("请让 WorkBuddy 将结果文件保存为 UTF-8 JSON。") from None
        self._last_result_stamp = stamp
        return parse_answer_text(text)

    def close(self):
        self._directory.cleanup()
