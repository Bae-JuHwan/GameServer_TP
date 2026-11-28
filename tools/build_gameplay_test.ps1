$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1
if (-not $installation) { throw 'Visual Studio C++ build tools are required.' }
$vcvars = Join-Path $installation 'VC/Auxiliary/Build/vcvars64.bat'
New-Item -ItemType Directory -Force -Path (Join-Path $repoRoot '.load-test/integration') | Out-Null
# Deliberately exclude database.cpp. All game/network/AI sources are production files.
$compile = 'cl /nologo /EHsc /std:c++17 /O2 /MD /D RPG_TEST_DATABASE_FIXTURE /I Server\Server /I Server\packages\lua.5.5.0\build\native\include Server\Server\GameServer.cpp Server\Server\server_network.cpp Server\Server\server_types.cpp Server\Server\server_world.cpp Server\Server\packet_utils.cpp Server\Server\monster_ai.cpp Server\Server\monster_spawner.cpp Server\Server\npc_spawner.cpp Server\Server\potion_spawner.cpp tools\test_database_fixture.cpp /Fo:.load-test\integration\ /Fe:.load-test\integration\Server.exe Server\packages\lua.5.5.0\build\native\lib\x64\v143\Release\lua_static.lib ws2_32.lib'
Push-Location -LiteralPath $repoRoot
try {
    & cmd.exe /d /c "`"$vcvars`" && $compile"
    if ($LASTEXITCODE -ne 0) { throw "Integration build failed: $LASTEXITCODE" }
} finally { Pop-Location }
