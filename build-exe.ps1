$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Prefer the local environment created by run.ps1; fall back to the interpreter
# that is already on PATH (this is what the GitHub Actions runner uses).
$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path $venvPython) {
    $python = $venvPython
}
else {
    $python = (Get-Command python -ErrorAction Stop).Source
    Write-Host "Ambiente .venv non trovato: uso $python"
}

& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Aggiornamento di pip non riuscito.' }

& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Installazione strumenti di packaging non riuscita.' }

# --paths . lets PyInstaller resolve `import ps5_frame_analyzer` while the entry
# point lives inside the package folder.
& $python -m PyInstaller --noconfirm --clean --windowed --onedir `
    --name PS5FrameAnalyzer `
    --distpath dist `
    --workpath build `
    --specpath build `
    --paths $PSScriptRoot `
    --collect-all windows_capture `
    --hidden-import win32gui `
    --hidden-import win32con `
    --exclude-module tkinter `
    .\ps5_frame_analyzer\__main__.py
if ($LASTEXITCODE -ne 0) { throw 'Creazione EXE non riuscita.' }

$exe = Join-Path $PSScriptRoot 'dist\PS5FrameAnalyzer\PS5FrameAnalyzer.exe'
if (-not (Test-Path $exe)) { throw "EXE non trovato in $exe" }

Write-Host ''
Write-Host "EXE creato: $exe"
Write-Host 'Distribuire l''intera cartella dist\PS5FrameAnalyzer (contiene le librerie Qt).'
