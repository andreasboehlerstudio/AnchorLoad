param(
    [Parameter(Mandatory=$true)][string] $Python,
    [Parameter(Mandatory=$true)][string] $BuildDir,
    [Parameter(Mandatory=$true)][string] $Destination
)
$ErrorActionPreference = 'Stop'
$JarHash = 'b288c25b308e29aa203a8b1ccd5ae50ab00752a628d86c79087864aaf7d33a0d'
$JavaHash = '739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795'
$JavaRelease = 'https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jre_x64_windows_hotspot_17.0.21.1_2.zip'
if (Test-Path -LiteralPath $BuildDir) { throw "Bitte ein neues Arbeitsverzeichnis für den JDownloader-Build wählen: $BuildDir" }
$Engine = Join-Path $BuildDir 'probe\engine'
$Components = Join-Path $Destination 'components'
New-Item -ItemType Directory -Force $Engine,$Components | Out-Null
$Jre = Join-Path $Components 'temurin-jre.zip'
$Jar = Join-Path $Engine 'JDownloader.jar'
Invoke-WebRequest -UseBasicParsing -Uri $JavaRelease -OutFile $Jre
if ((Get-FileHash -LiteralPath $Jre -Algorithm SHA256).Hash -ne $JavaHash) { throw 'Temurin-Prüfsumme weicht ab.' }
Invoke-WebRequest -UseBasicParsing -Uri 'https://installer.jdownloader.org/JDownloader.jar' -OutFile $Jar
if ((Get-FileHash -LiteralPath $Jar -Algorithm SHA256).Hash -ne $JarHash) { throw 'JDownloader-Bootstrap wurde geändert. Für den ursprünglichen Stand den components-Ordner aus der Ausgabe angeben.' }
$JavaRoot = Join-Path $BuildDir 'java'
Expand-Archive -LiteralPath $Jre -DestinationPath $JavaRoot
$Java = Join-Path $JavaRoot 'jdk-17.0.21.1+2-jre\bin\java.exe'
Push-Location $Engine
try {
    foreach ($Pass in @(1,2)) {
        & $Java '-Djava.awt.headless=true' -jar $Jar -norestart -help
        if ($LASTEXITCODE -ne 0) { throw "JDownloader-Updater fehlgeschlagen (Durchgang $Pass)." }
    }
} finally {
    Pop-Location
}
if (-not (Test-Path -LiteralPath (Join-Path $Engine 'Core.jar'))) { throw 'JDownloader-Update unvollständig.' }
$PackScript = Join-Path $BuildDir 'pack_engine.py'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'pack_engine.py') -Destination $PackScript
& $Python $PackScript
if ($LASTEXITCODE -ne 0) { throw 'Komponentenarchiv konnte nicht gepackt werden.' }
$Packed = Join-Path $BuildDir 'jd-engine.zip'
$Hash = (Get-FileHash -LiteralPath $Packed -Algorithm SHA256).Hash.ToLowerInvariant()
Copy-Item -LiteralPath $Packed -Destination $Components
$Bridge = Join-Path $Destination 'app\hafen\jdbridge.py'
$Old = [IO.File]::ReadAllText($Bridge)
$Pattern = '(?m)^ENGINE_SHA256 = "[a-fA-F0-9]{64}"'
if ([regex]::Matches($Old, $Pattern).Count -ne 1) { throw 'Prüfsummenkonstante ist nicht eindeutig.' }
$New = [regex]::Replace($Old, $Pattern, ('ENGINE_SHA256 = "' + $Hash + '"'))
[IO.File]::WriteAllText($Bridge, $New, [Text.UTF8Encoding]::new($false))
$Notice = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'Hoster-Komponenten.txt')
$Notice += "`r`nLokaler Neubau am $(Get-Date -Format yyyy-MM-dd). Für diesen Build gilt die SHA-256-Prüfsumme $Hash. Details des neu bezogenen Builds stehen in build.json im jd-engine.zip.`r`n"
[IO.File]::WriteAllText((Join-Path $Components 'Hoster-Komponenten.txt'), $Notice, [Text.UTF8Encoding]::new($false))
