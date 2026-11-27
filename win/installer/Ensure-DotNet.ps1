$ErrorActionPreference = 'Stop'

$desktopRoot = Join-Path $env:ProgramFiles 'dotnet\shared\Microsoft.WindowsDesktop.App'
function Get-DotNet10Desktop {
    if (-not (Test-Path -LiteralPath $desktopRoot)) { return @() }
    return @(
        Get-ChildItem -LiteralPath $desktopRoot -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^10\.' }
    )
}

$existing = Get-DotNet10Desktop
if ($existing.Count -gt 0) {
    Write-Host "已检测到 .NET 10 Desktop Runtime: $($existing[-1].Name)"
    exit 0
}

$url = 'https://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe'
$target = Join-Path $env:TEMP 'AirShare-windowsdesktop-runtime-10-x64.exe'
try {
    Write-Host '未检测到 .NET 10 Desktop Runtime，开始下载官方安装程序…'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $target

    $signature = Get-AuthenticodeSignature -FilePath $target
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft') {
        throw '下载的 .NET 安装程序签名校验失败。'
    }

    Write-Host '正在静默安装 .NET 10 Desktop Runtime…'
    $process = Start-Process -FilePath $target -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    if ($process.ExitCode -ne 0 -and $process.ExitCode -ne 3010) {
        throw ".NET 安装程序返回退出码 $($process.ExitCode)。"
    }
} catch {
    Write-Host "自动安装 .NET 10 Desktop Runtime 失败：$($_.Exception.Message)"
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue }
    exit 1
}

if (Test-Path -LiteralPath $target) {
    Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
}

$installed = Get-DotNet10Desktop
if ($installed.Count -eq 0) {
    Write-Host '安装完成后仍未检测到 Microsoft.WindowsDesktop.App 10.x。'
    exit 1
}
Write-Host "已安装 .NET 10 Desktop Runtime: $($installed[-1].Name)"
exit 0
