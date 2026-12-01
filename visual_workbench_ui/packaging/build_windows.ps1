param(
    [string]$Python,
    [switch]$UseExistingDependencies
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$VersionCheck = 'import sys; sys.exit(sys.version_info < (3, 12))'

function Invoke-PythonStep {
    param(
        [string]$Step,
        [string[]]$Arguments
    )
    & $PythonExecutable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed (exit $LASTEXITCODE)."
    }
}

Push-Location -LiteralPath $ProjectRoot
try {
    if ($Python) {
        $PythonExecutable = (Resolve-Path -LiteralPath $Python).Path
    } else {
        $PythonExecutable = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
        if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
            $candidates = @()
            $launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue
            if ($launcher) {
                $candidates += @{ Executable = $launcher.Source; Options = @("-3") }
            }
            foreach ($name in @("python", "python3")) {
                $candidate = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
                if ($candidate -and $candidate.Source -notlike "*\WindowsApps\*") {
                    $candidates += @{ Executable = $candidate.Source; Options = @() }
                }
            }
            $created = $false
            foreach ($candidate in $candidates) {
                $options = $candidate.Options
                $bootstrap = $candidate.Executable
                & $bootstrap @options -c $VersionCheck *> $null
                if ($LASTEXITCODE -ne 0) { continue }
                & $bootstrap @options -m venv .venv
                if ($LASTEXITCODE -ne 0) { throw "创建打包虚拟环境失败 (exit $LASTEXITCODE)。" }
                $created = $true
                break
            }
            if (-not $created) {
                throw "未找到 Python 3.12 或更高版本。请安装后重试，或通过 -Python 指定现有解释器。"
            }
        }
    }

    Invoke-PythonStep "Python version check" @("-c", $VersionCheck)
    if (-not $UseExistingDependencies) {
        Invoke-PythonStep "Dependency installation" @("-m", "pip", "install", "-e", ".[test,build]")
    }
    Invoke-PythonStep "pytest" @("-m", "pytest", "-q")
    Invoke-PythonStep "PyInstaller" @("-m", "PyInstaller", "--noconfirm", "packaging\visual_workbench.spec")

    $exeRelativePath = "dist\电商视觉工作台.exe"
    if ($env:WORKBENCH_ONEDIR -eq "1") {
        $exeRelativePath = "dist\电商视觉工作台\电商视觉工作台.exe"
    }
    $exePath = Join-Path $ProjectRoot $exeRelativePath
    if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) {
        throw "未找到构建产物 $exePath"
    }

    $previousQtPlatform = $env:QT_QPA_PLATFORM
    try {
        $env:QT_QPA_PLATFORM = "offscreen"
        $selfTest = Start-Process -FilePath $exePath -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
        if ($selfTest.ExitCode -ne 0) {
            throw "EXE 启动自检失败 (exit $($selfTest.ExitCode))。"
        }
    } finally {
        $env:QT_QPA_PLATFORM = $previousQtPlatform
    }

    Write-Host "EXE 启动自检通过"
    Get-FileHash -LiteralPath $exePath -Algorithm SHA256
} finally {
    Pop-Location
}
