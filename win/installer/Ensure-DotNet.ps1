$ErrorActionPreference = 'Stop'

$logDir = Join-Path $env:ProgramData 'AirShare'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logPath = Join-Path $logDir 'install-dotnet.log'
$statusDir = Join-Path $env:TEMP 'AirShare-dotnet'
New-Item -ItemType Directory -Force -Path $statusDir | Out-Null
$phasePath = Join-Path $statusDir 'install-dotnet.phase'
$percentPath = Join-Path $statusDir 'install-dotnet.percent'
$donePath = Join-Path $statusDir 'install-dotnet.done'

function Write-InstallLog {
    param([string]$Message)
    $line = "$(Get-Date -Format o) $Message"
    Write-Host $line
    Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
}

function Set-DotNetStatus {
    param([string]$Phase, [int]$Percent)
    try {
        Set-Content -LiteralPath $phasePath -Value $Phase -NoNewline -Encoding ASCII
        Set-Content -LiteralPath $percentPath -Value ([string]$Percent) -NoNewline -Encoding ASCII
    } catch {
        # The NSIS UI is only a reporter; download/install must continue.
    }
}

function Complete-DotNetStatus {
    param([int]$ExitCode)
    try {
        Set-Content -LiteralPath $donePath -Value ([string]$ExitCode) -NoNewline -Encoding ASCII
    } catch {
        # Nothing else can be done if the status file cannot be written.
    }
    exit $ExitCode
}

function Get-DotNet10Desktop {
    param([string]$ProgramFilesRoot)
    $desktopRoot = Join-Path $ProgramFilesRoot 'dotnet\shared\Microsoft.WindowsDesktop.App'
    if (-not (Test-Path -LiteralPath $desktopRoot)) { return @() }
    return @(
        Get-ChildItem -LiteralPath $desktopRoot -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^10\.' }
    )
}

function Download-WithProgress {
    param([string]$Url, [string]$Target)

    $request = [System.Net.HttpWebRequest]::Create($Url)
    $request.AllowAutoRedirect = $true
    $request.UserAgent = 'AirShare-Setup/0.2'
    $request.Timeout = 30000
    $request.ReadWriteTimeout = 120000
    try { $request.Proxy = [System.Net.WebRequest]::DefaultWebProxy } catch { }

    $response = $null
    $stream = $null
    $file = $null
    try {
        $response = $request.GetResponse()
        $total = $response.ContentLength
        $stream = $response.GetResponseStream()
        $file = [System.IO.File]::Open($Target, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
        $buffer = New-Object byte[] (128 * 1024)
        $received = 0
        $lastWrite = [DateTime]::MinValue
        Set-DotNetStatus 'downloading' 0

        while (($count = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
            $file.Write($buffer, 0, $count)
            $received += $count
            $now = Get-Date
            if (($now - $lastWrite).TotalMilliseconds -ge 500) {
                $percent = if ($total -gt 0) { [int][Math]::Floor(($received * 100.0) / $total) } else { 0 }
                Set-DotNetStatus 'downloading' ([Math]::Max(0, [Math]::Min(100, $percent)))
                $lastWrite = $now
            }
        }
        $file.Flush()
        Set-DotNetStatus 'downloading' 100
    } finally {
        if ($file) { $file.Dispose() }
        if ($stream) { $stream.Dispose() }
        if ($response) { $response.Dispose() }
    }
}

try {
    Write-InstallLog '脚本启动。'
    Set-DotNetStatus 'checking' 0

    # NSIS is a 32-bit process. ProgramW6432 is the real 64-bit Program Files
    # path even when this script is launched by 32-bit PowerShell.
    $programFiles = $env:ProgramW6432
    if ([string]::IsNullOrWhiteSpace($programFiles)) { $programFiles = $env:ProgramFiles }
    Write-InstallLog "ProgramW6432=$($env:ProgramW6432); ProgramFiles=$programFiles"

    $existing = Get-DotNet10Desktop -ProgramFilesRoot $programFiles
    if ($existing.Count -gt 0) {
        Write-InstallLog "已检测到 .NET 10 Desktop Runtime: $($existing[-1].Name)"
        Set-DotNetStatus 'ready' 100
        Complete-DotNetStatus 0
    }

    $url = 'https://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe'
    $target = Join-Path $env:TEMP 'AirShare-windowsdesktop-runtime-10-x64.exe'
    Write-InstallLog '未检测到 .NET 10 Desktop Runtime，开始下载官方安装程序…'

    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $downloaded = $false
    try {
        Download-WithProgress -Url $url -Target $target
        $downloaded = $true
        Write-InstallLog '分块下载完成。'
    } catch {
        Write-InstallLog "分块下载失败：$($_.Exception.Message)"
        if (Test-Path -LiteralPath $target) {
            Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        }
    }

    if (-not $downloaded) {
        Set-DotNetStatus 'downloading' 0
        try {
            Write-InstallLog '尝试 BITS 下载…'
            Start-BitsTransfer -Source $url -Destination $target -Description 'AirShare .NET 10 runtime'
            $downloaded = $true
            Write-InstallLog '通过 BITS 下载完成。'
        } catch {
            Write-InstallLog "BITS 失败：$($_.Exception.Message)"
        }
    }

    if (-not $downloaded) {
        Set-DotNetStatus 'downloading' 0
        try {
            $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
            if (-not (Test-Path -LiteralPath $curl)) { throw '系统中没有 curl.exe' }
            Write-InstallLog '尝试 curl.exe 下载…'
            & $curl --fail --location --retry 3 --output $target $url
            if ($LASTEXITCODE -ne 0) { throw "curl.exe 退出码 $LASTEXITCODE" }
            $downloaded = $true
            Write-InstallLog '通过 curl.exe 下载完成。'
        } catch {
            Write-InstallLog "curl 失败：$($_.Exception.Message)"
        }
    }

    if (-not $downloaded) {
        throw '下载 .NET 10 Desktop Runtime 失败。'
    }

    Set-DotNetStatus 'verifying' 100
    $signature = Get-AuthenticodeSignature -FilePath $target
    if ($signature.Status -ne 'Valid') {
        throw "下载的 .NET 安装程序签名状态不是 Valid，而是 $($signature.Status)。"
    }
    if ($signature.SignerCertificate.Subject -notmatch 'Microsoft') {
        throw '下载的 .NET 安装程序签名主体不是 Microsoft。'
    }
    Write-InstallLog "签名校验通过：$($signature.SignerCertificate.Subject)"

    Set-DotNetStatus 'installing' 100
    Write-InstallLog '正在静默安装 .NET 10 Desktop Runtime…'
    $process = Start-Process -FilePath $target -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    Write-InstallLog "安装程序退出码：$($process.ExitCode)"
    if ($process.ExitCode -ne 0 -and $process.ExitCode -ne 3010) {
        throw ".NET 安装程序返回退出码 $($process.ExitCode)。"
    }

    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
    }

    $installed = Get-DotNet10Desktop -ProgramFilesRoot $programFiles
    if ($installed.Count -eq 0) {
        throw "安装完成后仍未检测到 $programFiles\dotnet\shared\Microsoft.WindowsDesktop.App\10.x。"
    }
    Write-InstallLog "已安装 .NET 10 Desktop Runtime: $($installed[-1].Name)"
    Complete-DotNetStatus 0
} catch {
    Write-InstallLog "失败：$($_.Exception.Message)"
    Complete-DotNetStatus 1
}
