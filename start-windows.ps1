param([switch]$NoBrowser)

$ErrorActionPreference = 'Stop'

if ($NoBrowser) {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
}

function Complete-CizhouStartup {
    param([string]$Address)

    if ($NoBrowser) {
        Write-Output "CIZHOU_READY $Address"
    } else {
        Start-Process $Address
    }
}

function Test-CizhouReady {
    param([string]$Address)

    try {
        $status = Invoke-RestMethod -Uri "$Address/api/status" -UseBasicParsing -TimeoutSec 2
        return $status.connected -eq $true -and $null -ne $status.counts.'en-zh'
    } catch {
        return $false
    }
}

function Get-DockerEngine {
    param([string]$DockerPath)

    # Windows PowerShell may expose native stderr as an error record.
    $ErrorActionPreference = 'SilentlyContinue'
    $engine = & $DockerPath version --format '{{.Server.Os}}' 2>$null
    if ($LASTEXITCODE -eq 0) {
        return $engine
    }
}

try {
    if ($NoBrowser -and $env:CIZHOU_PROJECT_DIR) {
        Set-Location -LiteralPath $env:CIZHOU_PROJECT_DIR
    } else {
        Set-Location -LiteralPath $PSScriptRoot
    }
    $docker = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue
    $port = 8765
    if ($docker) {
        $configJson = & $docker.Source compose config --format json
        if ($LASTEXITCODE -ne 0) {
            throw '无法读取 Docker Compose 配置。请检查 Docker Compose 和仓库内的 .env 文件。'
        }
        $config = $configJson | ConvertFrom-Json
        $port = [int]$config.services.lingo.environment.LINGO_WEB_PORT
    } elseif ($env:LINGO_WEB_PORT) {
        $port = [int]$env:LINGO_WEB_PORT
    }
    if ($port -lt 1 -or $port -gt 65535) {
        throw 'LINGO_WEB_PORT 必须是 1 至 65535 之间的端口。'
    }
    $address = "http://127.0.0.1:$port"
    if (Test-CizhouReady $address) {
        Complete-CizhouStartup $address
        exit 0
    }
    if (-not $docker) {
        throw '请先安装 Docker Desktop，或启动现有的 Linux / WSL 词舟服务。'
    }

    $engine = Get-DockerEngine $docker.Source
    if (-not $engine) {
        $desktop = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
            (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
            (Join-Path (Split-Path -Parent $docker.Source) '..\..\Docker Desktop.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
        if (-not $desktop) {
            throw 'Docker 引擎尚未启动。请打开 Docker Desktop 后重试。'
        }

        Write-Host '正在启动 Docker Desktop…'
        Start-Process -FilePath $desktop -WindowStyle Hidden
        $deadline = (Get-Date).AddSeconds(120)
        do {
            Start-Sleep -Seconds 2
            $engine = Get-DockerEngine $docker.Source
        } until ($engine -or (Get-Date) -ge $deadline)
        if (-not $engine) {
            throw '等待 Docker Desktop 超时。请确认它已启动，再双击启动器。'
        }
    }
    if ($engine -ne 'linux') {
        throw '请将 Docker Desktop 切换到 Linux 容器模式，再双击启动器。'
    }

    Write-Host '正在启动词舟。首次运行需要下载依赖并构建镜像…'
    & $docker.Source compose up -d --wait --wait-timeout 120 lingo
    if ($LASTEXITCODE -ne 0) {
        throw '词舟启动失败，请查看上面的 Docker 输出。'
    }
    if (-not (Test-CizhouReady $address)) {
        throw "服务暂未就绪，请检查 $address 的端口和 Docker 日志。"
    }
    Complete-CizhouStartup $address
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
