"""Run a local WorkBuddy CLI using its documented JSONL protocol."""
from __future__ import annotations

import json
import shutil
import os
import queue
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from .performance_draft import parse_answer_text
from .workbuddy_task import installed_workbuddy

_OPTIONS = (
    "--print", "--input-format", "stream-json", "--output-format", "stream-json",
    "--verbose", "--no-session-persistence", "--tools", "",
    "--permission-mode", "dontAsk", "--strict-mcp-config", "--mcp-config",
    '{"mcpServers":{}}', "--max-turns", "1",
)
_MAX_OUTPUT = 2 * 1024 * 1024


@dataclass(frozen=True)
class Command:
    program: str
    arguments: tuple[str, ...]
    environment: dict[str, str]


def _script_command(script: Path, runtime: Path | None = None) -> Command:
    environment = {}
    if runtime is not None:
        environment = {"ELECTRON_RUN_AS_NODE": "1", "CODEBUDDY_FORCE_LITE_WB_BUNDLE": "1"}
    else:
        node = shutil.which("node")
        if not node:
            raise ValueError("运行所选 WorkBuddy 脚本需要 Node.js，请安装后重试或选择独立的 codebuddy.exe。")
        runtime = Path(node)
    return Command(str(runtime), (str(script), *_OPTIONS), environment)


def find_command(override: str = "") -> Command:
    if override.strip():
        path = Path(override.strip()).expanduser()
        if not path.is_file():
            raise ValueError("WorkBuddy 命令行路径不存在，请在模型设置中重新选择。")
        if path.suffix.lower() in {".cmd", ".bat"}:
            raise ValueError("请选择实际的 codebuddy.exe 或 CLI 脚本路径，不能使用 .cmd/.bat 快捷启动器。")
        if len(path.parents) >= 4 and path.parent.name == "bin" and path.parents[2].name == "app.asar.unpacked":
            app_root = path.parents[3].parent
            for runtime in (app_root / "WorkBuddy.exe", app_root / "WorkBuddyAI.exe", app_root / "MacOS/Electron"):
                if runtime.is_file():
                    return _script_command(path, runtime)
        if not path.suffix:
            try:
                with path.open("rb") as source:
                    header = source.read(128)
            except OSError:
                raise ValueError("无法读取 WorkBuddy 命令行路径，请检查文件权限。") from None
            if b"\0" in header or (header.startswith(b"#!") and b"node" not in header.split(b"\n", 1)[0]):
                return Command(str(path), _OPTIONS, {})
        if path.suffix.lower() in {".js", ".cjs", ".mjs"} or path.suffix == "":
            return _script_command(path)
        return Command(str(path), _OPTIONS, {})

    executable = installed_workbuddy()
    if executable is not None:
        resources = [executable.parent / "resources", executable.parent.parent / "Resources"]
        for folder in resources:
            script = folder / "app.asar.unpacked/cli/bin/codebuddy"
            if script.is_file():
                return _script_command(script, executable)
    for name in ("codebuddy", "codebuddy-code", "cbc"):
        found = shutil.which(name)
        if found and Path(found).suffix.lower() not in {".cmd", ".bat"}:
            path = Path(found)
            if path.suffix.lower() in {".js", ".cjs", ".mjs"}:
                return _script_command(path)
            return Command(str(path), _OPTIONS, {})
    raise ValueError("未找到可自动调用的 WorkBuddy。请安装/更新客户端，或在模型设置中选择命令行路径，也可切换 API。")


def encode_input(messages: list[dict]) -> bytes:
    content = []
    for message in messages:
        body = message["content"]
        if isinstance(body, str):
            content.append({"type": "text", "text": body})
            continue
        for part in body:
            if part["type"] == "text":
                content.append({"type": "text", "text": part["text"]})
            elif part["type"] == "image_url":
                url = part["image_url"]["url"]
                if not url.startswith("data:image/") or ";base64," not in url:
                    raise ValueError("WorkBuddy 只接收本次选择的截图，请重新选择图片。")
                media, data = url[5:].split(";base64,", 1)
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": media, "data": data,
                }})
    message = {"type": "user", "message": {"role": "user", "content": content}}
    return (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")


class ResultStream:
    def __init__(self):
        self._pending = b""
        self._size = 0

    def feed(self, data: bytes, *, final: bool = False) -> dict | None:
        self._size += len(data)
        if self._size > _MAX_OUTPUT:
            raise ValueError("WorkBuddy 返回内容过大，请减少记录后重试。")
        self._pending += data
        lines = self._pending.split(b"\n")
        self._pending = b"" if final else lines.pop()
        for line in lines:
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue  # CLI startup diagnostics are not protocol events.
            if not isinstance(event, dict) or event.get("type") != "result":
                continue
            if event.get("is_error") or event.get("subtype", "success") != "success":
                detail = json.dumps(event.get("errors", event.get("result", "")), ensure_ascii=False).lower()
                if any(term in detail for term in ("authentication", "unauthorized", "login", "登录")):
                    raise ValueError("WorkBuddy 命令行尚未登录或登录已过期，请先完成该入口的登录，再重试；也可切换 API。")
                raise ValueError("WorkBuddy 未能完成本次生成，请检查账号、模型额度和网络后重试，或切换 API。")
            structured = event.get("structured_output")
            if isinstance(structured, dict):
                return structured
            return parse_answer_text(event.get("result"))
        return None


class LocalTask:
    """Own one subprocess independently of Qt widget lifetimes."""

    def __init__(self, command: Command, payload: bytes):
        self._command = command
        self._payload = payload
        self._directory = tempfile.TemporaryDirectory(prefix="workbench-performance-", ignore_cleanup_errors=True)
        self.folder = Path(self._directory.name)
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._results: queue.Queue = queue.Queue(maxsize=1)
        self._thread = threading.Thread(target=self._run, name="workbench-performance", daemon=True)
        self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def _write_input(self, process: subprocess.Popen):
        try:
            with process.stdin:
                process.stdin.write(self._payload)
        except (OSError, ValueError):
            pass  # Startup/exit errors are reported by the owner thread.

    def _run(self):
        process = None
        writer = None
        try:
            environment = os.environ.copy()
            environment.update(self._command.environment)
            with self._lock:
                if self._cancelled.is_set():
                    return
                try:
                    process = subprocess.Popen(
                        [self._command.program, *self._command.arguments],
                        cwd=self.folder, env=environment, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    )
                except OSError:
                    raise ValueError("无法启动 WorkBuddy 命令行，请检查模型设置中的路径，或切换 API。输入已保留。") from None
                self._process = process
            writer = threading.Thread(target=self._write_input, args=(process,), daemon=True)
            writer.start()
            stream = ResultStream()
            answer = None
            with process.stdout:
                while chunk := process.stdout.read(65536):
                    result = stream.feed(chunk)
                    if result is not None:
                        answer = result
                result = stream.feed(b"", final=True)
                if result is not None:
                    answer = result
            code = process.wait()
            if not self._cancelled.is_set():
                if code != 0 or answer is None:
                    raise ValueError("WorkBuddy 已退出但未返回有效结果，请检查命令行登录、模型和网络，或切换 API。输入已保留。")
                self._results.put(answer)
        except (ValueError, OSError) as exc:
            if not self._cancelled.is_set():
                self._results.put(ValueError(str(exc)))
        finally:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                process.wait()
            if writer is not None:
                writer.join(timeout=1)
            with self._lock:
                self._process = None
            self._payload = b""
            self._directory.cleanup()

    def read_result(self) -> dict | None:
        try:
            result = self._results.get_nowait()
        except queue.Empty:
            return None
        if isinstance(result, ValueError):
            raise result
        return result

    def close(self):
        self._cancelled.set()
        with self._lock:
            process = self._process
            if process is not None and process.poll() is None:
                process.kill()
        self._thread.join(timeout=1)
