$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

try {
    $pythonInVenv = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

    if (-not (Test-Path $pythonInVenv)) {
        # 依次尝试 py、python、python3；注意跳过 Microsoft Store 的 python.exe 占位 stub
        $candidates = @()
        $pyCmd = Get-Command py -ErrorAction SilentlyContinue
        if ($null -ne $pyCmd) { $candidates += @("py", "-3.12") }
        foreach ($name in @("python", "python3")) {
            $cmd = Get-Command $name -ErrorAction SilentlyContinue
            if ($null -ne $cmd -and $cmd.Source -notlike "*WindowsApps*") {
                $candidates += @($name)
            }
        }
        if ($candidates.Count -eq 0) {
            throw "未找到可用的 Python。请从 python.org 安装 Python 3.12 或更高版本（不要只用 Microsoft Store 占位版本），安装时勾选 Add to PATH。"
        }
        $venvCreated = $false
        for ($i = 0; $i -lt $candidates.Count; $i++) {
            $exe = $candidates[$i]
            $extraArgs = @()
            if ($exe -eq "py" -and ($i + 1) -lt $candidates.Count -and $candidates[$i + 1] -eq "-3.12") {
                $extraArgs = @("-3.12")
                $i++
            }
            & $exe @extraArgs -m venv .venv
            if (Test-Path $pythonInVenv) { $venvCreated = $true; break }
        }
        if (-not $venvCreated) {
            throw "虚拟环境创建失败：$pythonInVenv"
        }
    }

    if (-not (Test-Path $pythonInVenv)) {
        throw "虚拟环境创建失败：$pythonInVenv"
    }

    & $pythonInVenv -m pip install -e ".[test]"
    & $pythonInVenv -m pytest -q
    & $pythonInVenv -m PyInstaller --noconfirm --clean packaging\visual_workbench.spec

    $exePath = Join-Path $ProjectRoot "dist\电商视觉工作台.exe"
    if (-not (Test-Path $exePath)) {
        throw "构建命令结束，但没有找到 $exePath"
    }

    Write-Host "构建完成：$exePath" -ForegroundColor Green
    Read-Host "按回车关闭窗口"
    exit 0
} catch {
    Write-Host "构建失败：$($_.Exception.Message)" -ForegroundColor Red
    Read-Host "按回车关闭窗口"
    exit 1
}
