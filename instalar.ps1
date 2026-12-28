# Instala el plugin en GOG Galaxy. Cierra Galaxy antes de ejecutarlo.
$ErrorActionPreference = 'Stop'
if (Get-Process GalaxyClient -ErrorAction SilentlyContinue) { throw 'Cierra GOG Galaxy (tambien en la bandeja) y vuelve a ejecutarlo.' }
$plugins = Join-Path $env:LOCALAPPDATA 'GOG.com\Galaxy\plugins\installed'
$target = Join-Path $plugins 'battlenet_ba170431-0649-482f-863b-d248592f1842'
if (-not (Test-Path -LiteralPath $plugins)) { throw "No se encuentra $plugins" }
if (Test-Path -LiteralPath $target) {
    # Fuera de "installed": Galaxy carga todas las carpetas que haya dentro.
    $backup = Join-Path ([Environment]::GetFolderPath('MyDocuments')) ('GOG-battlenet-plugin-backup-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Move-Item -LiteralPath $target -Destination $backup
    "Copia de seguridad: $backup"
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'src') -Destination $target -Recurse
'README.md', 'CHANGELOG.md', 'LICENSE' | ForEach-Object { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $_) -Destination $target }
'Instalado: ' + (Get-Content -LiteralPath (Join-Path $target 'manifest.json') -Raw | ConvertFrom-Json).version