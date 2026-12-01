from pathlib import Path
import os
import shutil
import subprocess

import pytest


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell required")
def test_build_stops_after_a_test_failure(tmp_path):
    script_dir = tmp_path / "packaging"
    script_dir.mkdir()
    source = Path(__file__).resolve().parents[1] / "packaging" / "build_windows.ps1"
    script = script_dir / source.name
    shutil.copyfile(source, script)
    python = tmp_path / "test-python.cmd"
    python.write_bytes(
        b'@echo off\r\n'
        b'if "%1"=="-c" exit /b 0\r\n'
        b'if "%2"=="pytest" (\r\n'
        b'    echo SIMULATED_TEST_FAILURE\r\n'
        b'    exit /b 23\r\n'
        b')\r\n'
        b'if "%2"=="PyInstaller" echo UNEXPECTED_BUILD\r\n'
        b'exit /b 0\r\n'
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script), "-Python", str(python), "-UseExistingDependencies"],
        capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert b"SIMULATED_TEST_FAILURE" in output and b"exit 23" in output
    assert b"UNEXPECTED_BUILD" not in output
