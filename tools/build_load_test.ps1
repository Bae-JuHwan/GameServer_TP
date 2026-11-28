$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$msbuild = & $vswhere -latest -products '*' -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
if (-not $msbuild) { throw 'Visual Studio C++ build tools and MSBuild are required.' }
$outputDirectory = (Join-Path $repoRoot '.load-test/bin').Replace('\', '/')
$intermediateDirectory = (Join-Path $repoRoot '.load-test/obj').Replace('\', '/')
& $msbuild (Join-Path $repoRoot 'Server/Server.sln') /p:Configuration=Release /p:Platform=x64 "/p:OutDir=$outputDirectory/" "/p:IntDir=$intermediateDirectory/" /v:minimal /nologo
if ($LASTEXITCODE -ne 0) { throw "MSBuild failed: $LASTEXITCODE" }
