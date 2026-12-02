param(
    [string] $Components,
    [string] $BuildDir = (Join-Path $PSScriptRoot '..\.anchorload-build')
)
$ErrorActionPreference = 'Stop'

function Invoke-Checked([string] $Command, [string[]] $Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command ist mit Rückgabewert $LASTEXITCODE beendet worden." }
}

$SourceDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$BuildDir = [IO.Path]::GetFullPath($BuildDir)
$Destination = Join-Path $BuildDir 'AnchorLoad'
if (Test-Path -LiteralPath $Destination) { throw "Ziel existiert bereits: $Destination. Bitte ein neues BuildDir wählen." }
New-Item -ItemType Directory -Force $BuildDir | Out-Null
$Uv = (Get-Command uv -ErrorAction Stop).Source
Invoke-Checked $Uv @('python','install','3.13.15','3.11.15')
$PyMain = (& $Uv python find --managed-python 3.13.15 | Select-Object -Last 1)
if ($LASTEXITCODE -ne 0) { throw 'CPython 3.13.15 fehlt.' }
$PyImport = (& $Uv python find --managed-python 3.11.15 | Select-Object -Last 1)
if ($LASTEXITCODE -ne 0) { throw 'CPython 3.11.15 fehlt.' }
$GuiEnv = Join-Path $BuildDir 'gui-env'
$ImportEnv = Join-Path $BuildDir 'pyload-env'
$OldEnv = $env:UV_PROJECT_ENVIRONMENT
try {
    $env:UV_PROJECT_ENVIRONMENT = $GuiEnv
    Invoke-Checked $Uv @('sync','--project',$SourceDir,'--python',$PyMain,'--frozen','--no-dev','--no-install-package','nuitka')
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $OldEnv
}
Invoke-Checked $Uv @('venv',$ImportEnv,'--python',$PyImport)
$ImportPython = Join-Path $ImportEnv 'Scripts\python.exe'
$Lock = Join-Path $SourceDir 'app\hafen\pyload-runtime-requirements.txt'
Invoke-Checked $Uv @('pip','install','--python',$ImportPython,'--prerelease=allow','-r',$Lock)
$Icon = Get-ChildItem (Join-Path $SourceDir 'app\hafen') -Filter '*.ico' -File | Select-Object -First 1
if (-not $Icon) { throw 'Programmicon fehlt.' }
Invoke-Checked $PyMain @((Join-Path $PSScriptRoot 'package.py'),'--source',$SourceDir,'--python',(Split-Path $PyMain),'--venv',$GuiEnv,'--dest',$Destination,'--icon',$Icon.FullName)
Invoke-Checked $PyImport @((Join-Path $PSScriptRoot 'build_pyload_runtime.py'),(Split-Path $PyImport),$ImportEnv,(Join-Path $Destination 'pyload-runtime'))
$SourceInfo = Join-Path $PSScriptRoot 'Hoster-Komponenten.txt'
$ComponentsDest = Join-Path $Destination 'components'
New-Item -ItemType Directory $ComponentsDest | Out-Null
Invoke-Checked $PyMain @((Join-Path $PSScriptRoot 'build_recorder.py'), (Join-Path $BuildDir 'spytify-2.0.2.zip'), (Join-Path $ComponentsDest 'spytify'))
Invoke-Checked $PyMain @((Join-Path $PSScriptRoot 'build_streaming.py'), (Join-Path $BuildDir 'streaming-cache'), (Join-Path $ComponentsDest 'streaming'))
if ($Components) {
    foreach ($Name in @('jd-engine.zip','temurin-jre.zip')) {
        Copy-Item -LiteralPath (Join-Path $Components $Name) -Destination $ComponentsDest
    }
    Copy-Item -LiteralPath $SourceInfo -Destination $ComponentsDest
} else {
    & (Join-Path $PSScriptRoot 'build_hoster.ps1') -Python $PyMain -BuildDir (Join-Path $BuildDir 'hoster-build') -Destination $Destination
}
$Bridge = Join-Path $Destination 'app\hafen\jdbridge.py'
$BridgeText = [IO.File]::ReadAllText($Bridge)
foreach ($Item in @(@('JAVA_SHA256','temurin-jre.zip'), @('ENGINE_SHA256','jd-engine.zip'))) {
    $Expected = [regex]::Match($BridgeText, ('(?m)^' + $Item[0] + ' = "([a-f0-9]{64})"')).Groups[1].Value
    $Actual = (Get-FileHash -LiteralPath (Join-Path $ComponentsDest $Item[1]) -Algorithm SHA256).Hash
    if (-not $Expected -or $Actual -ne $Expected) { throw "Komponente $($Item[1]) entspricht nicht dem gebauten Programm." }
}
Write-Host "Fertig: $(Join-Path $Destination 'AnchorLoad.exe')"
