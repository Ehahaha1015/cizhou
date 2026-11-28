[CmdletBinding()]
param(
    [string]$OutputDirectory,
    [string]$WebViewPackage
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $root 'build\desktop'
}
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    throw '请在安装了 .NET Framework 4.8 的 64 位 Windows 上打包。'
}

$version = '1.0.4370.26'
$hash = 'EB2FAF9A00433FFD5879266242DF494528F7C397DF7622FFBAEFD2C08437852832BEA727446BA784EBF01861B958EAC3A75E741BA30FF098D11BC02D5B9159E7'
$cache = Join-Path $root "build\webview2-$version"
New-Item -ItemType Directory -Path $cache -Force | Out-Null
if (-not $WebViewPackage) {
    $WebViewPackage = Join-Path $cache "microsoft.web.webview2.$version.nupkg"
    if (-not (Test-Path -LiteralPath $WebViewPackage)) {
        $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
        Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 120 -OutFile "$WebViewPackage.download"
        Move-Item -LiteralPath "$WebViewPackage.download" -Destination $WebViewPackage
    }
}
if ((Get-FileHash -LiteralPath $WebViewPackage -Algorithm SHA512).Hash -ne $hash) {
    throw "WebView2 SDK 校验失败。请重新下载 $WebViewPackage。"
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$packageFiles = @(
    'lib/net462/Microsoft.Web.WebView2.Core.dll'
    'lib/net462/Microsoft.Web.WebView2.WinForms.dll'
    'runtimes/win-x64/native/WebView2Loader.dll'
    'LICENSE.txt'
    'NOTICE.txt'
)
$runtimeFiles = @()
$archive = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $WebViewPackage).ProviderPath)
try {
    foreach ($entryPath in $packageFiles) {
        $entry = $archive.GetEntry($entryPath)
        $destination = Join-Path $cache $entry.Name
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
        $runtimeFiles += "/resource:$destination,payload/runtime/$($entry.Name)"
    }
} finally {
    $archive.Dispose()
}

$backendFiles = @(
    '.dockerignore', 'Dockerfile', 'compose.yaml', 'Makefile', 'run-platform',
    'client.sh', 'docker-start.sh', 'start-windows.ps1', 'setup_admin.py', 'setup_deepseek.py',
    'web_gateway.py', 'documents.py', 'tests/test_platform.py',
    'data/dictionary.tsv', 'data/open-lexicon.tsv', 'data/batch-demo.txt', 'data/OPEN-LEXICON.md'
)
$backendFiles += Get-ChildItem (Join-Path $root 'src') -File |
    Where-Object Extension -In '.c', '.h' | ForEach-Object { "src/$($_.Name)" }
$backendFiles += Get-ChildItem (Join-Path $root 'web') -File | ForEach-Object { "web/$($_.Name)" }
$backendResources = $backendFiles | ForEach-Object {
    $path = Join-Path $root $_
    "/resource:$path,payload/backend/$_"
}

New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$output = Join-Path (Resolve-Path -LiteralPath $OutputDirectory).ProviderPath 'Cizhou.exe'
$sources = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | ForEach-Object FullName
$options = @(
    '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
    '/reference:System.dll', '/reference:System.Core.dll',
    '/reference:System.Drawing.dll', '/reference:System.Windows.Forms.dll',
    "/reference:$(Join-Path $cache 'Microsoft.Web.WebView2.Core.dll')",
    "/reference:$(Join-Path $cache 'Microsoft.Web.WebView2.WinForms.dll')",
    "/win32icon:$(Join-Path $root 'web\favicon.ico')",
    "/win32manifest:$(Join-Path $PSScriptRoot 'app.manifest')",
    "/out:$output"
)
& $compiler @options @runtimeFiles @backendResources @sources
if ($LASTEXITCODE -ne 0) {
    throw "桌面版编译失败（退出代码 $LASTEXITCODE）。"
}
Get-Item -LiteralPath $output
