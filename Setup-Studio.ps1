param([switch]$WithWhisper)
$ErrorActionPreference = 'Stop'
$appRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $appRoot
$studioPython = Join-Path $appRoot '.venv\Scripts\python.exe'
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv -and -not (Test-Path -LiteralPath $studioPython)) {
    throw 'Install uv or create a Python 3.12 environment in .venv, then run setup again.'
}
if ($uv) {
    $env:UV_CACHE_DIR = Join-Path $appRoot '.uv-cache'
    if (-not (Test-Path -LiteralPath $studioPython)) {
        & $uv.Source venv --python 3.12 .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Studio Python 3.12 environment.' }
    }
    & $uv.Source pip install --python $studioPython -r requirements.txt
} else {
    & $studioPython -m pip install -r requirements.txt
}
if ($LASTEXITCODE -ne 0) { throw 'Studio dependency installation failed.' }
if ($WithWhisper) {
    if ($uv) { & $uv.Source pip install --python $studioPython faster-whisper }
    else { & $studioPython -m pip install faster-whisper }
    if ($LASTEXITCODE -ne 0) { throw 'Optional local transcription installation failed.' }
}
if ($WithWhisper -and (-not (Test-Path 'Models/whisper-base.en/model.bin') -or
    -not (Test-Path 'Models/whisper-base.en/config.json'))) {
    $env:HF_HOME = Join-Path $appRoot '.hf-cache'
    & (Join-Path $appRoot '.venv\Scripts\hf.exe') download Systran/faster-whisper-base.en config.json model.bin tokenizer.json vocabulary.txt --local-dir Models/whisper-base.en
    if ($LASTEXITCODE -ne 0) { throw 'Could not download the local Whisper model.' }
}
Write-Host 'Setup complete. Open Start-Studio.cmd.'
