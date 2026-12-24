# Runs the model that writes answers directly on Windows, because Docker's own virtual machine cannot reach the graphics card.
# Started and stopped by BASLAT-TAM.bat. Everything it stores is in the folder "yapay-zeka". ASCII only: PowerShell 5.1 reads it as ANSI.
param(
  [switch]$Stop,
  [string]$Address = 'https://github.com/ggml-org/llama.cpp/releases/download/b12004/llama-b12004-bin-win-vulkan-x64.zip',
  [string]$Checksum = '1f023b6f1ddca7809ae594c0a2f604db5652340b593f92b365fbefa7302b05b8',
  [long]$ModelSize = 2740937888
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$folder = Join-Path $root 'yapay-zeka'
$pidFile = Join-Path $folder 'server.pid'
$log = Join-Path $folder 'server.log'
$program = Join-Path $folder 'b12004'

function Stop-Server {
  if (-not (Test-Path $pidFile)) { return }
  # First this script (it would start the server again), then the server. A number may belong to another program by now
  foreach ($id in @(Get-Content $pidFile)) {
    $running = Get-Process -Id ([int]$id) -ErrorAction SilentlyContinue
    if ($running -and $running.ProcessName -match '^(powershell|pwsh|llama-server)') { Stop-Process -Id $running.Id -Force -ErrorAction SilentlyContinue }
  }
  Remove-Item $pidFile -Force
}
if ($Stop) { Stop-Server; exit 0 }
New-Item -ItemType Directory -Force -Path $folder | Out-Null
Stop-Server
Set-Content $pidFile $PID

# The graphics card prepares its programs the first time a text of some length is read. Without this the first question takes 40 seconds
function Prepare-Card($process) {
  $header = @{ Authorization = "Bearer $env:LLAMA_API_KEY" }
  while (-not $process.HasExited) {
    try { Invoke-RestMethod 'http://127.0.0.1:8020/health' -TimeoutSec 5 | Out-Null; break } catch { Start-Sleep -Seconds 1 }
  }
  $schema = @{ type = 'json_schema'; json_schema = @{ name = 'answer'; schema = @{ type = 'object'; properties = @{ ok = @{ type = 'boolean' } }; required = @('ok') } } }
  foreach ($words in 1500, 700, 250, 60, 1500) {
    if ($process.HasExited) { return }
    $body = @{ messages = @(@{ role = 'user'; content = "$words " + ('one ' * $words) }); max_tokens = 24; temperature = 0 }
    if ($words -lt 500) { $body.response_format = $schema }
    try { Invoke-RestMethod 'http://127.0.0.1:8020/v1/chat/completions' -Method Post -Headers $header -ContentType 'application/json' -Body ($body | ConvertTo-Json -Depth 9) -TimeoutSec 180 | Out-Null }
    catch { Write-Host "Hazirlik adimi atlandi: $($_.Exception.Message)" }
  }
}

try {
  if (-not (Test-Path (Join-Path $program 'llama-server.exe'))) {
    Write-Host 'Yapay zeka programi indiriliyor (36 MB)...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $zip = Join-Path $folder 'program.zip'
    Invoke-WebRequest -UseBasicParsing -Uri $Address -OutFile $zip
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $Checksum) { Remove-Item $zip; throw 'Indirilen dosya beklenen dosya degil.' }
    Expand-Archive -Path $zip -DestinationPath "$program.tmp" -Force
    if (Test-Path $program) { Remove-Item $program -Recurse -Force }
    Rename-Item "$program.tmp" 'b12004'
    Remove-Item $zip
  }

  $model = Join-Path $folder 'model.gguf'
  if (-not (Test-Path $model)) {
    $inside = '/data/models/qwen3.5-4b/Qwen3.5-4B-Q4_K_M.gguf'  # appears there only when it is complete and checked
    Write-Host 'Model dosyasi bekleniyor...'
    # A program that writes to its error stream must not end this script
    $ErrorActionPreference = 'Continue'
    while ($true) {
      docker compose exec -T models test -f $inside 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { break }
      Start-Sleep -Seconds 10
    }
    Write-Host 'Model dosyasi kopyalaniyor (2,7 GB)...'
    docker compose cp "models:$inside" "$model.tmp" 2>$null | Out-Null
    $ErrorActionPreference = 'Stop'
    if ((Get-Item "$model.tmp").Length -ne $ModelSize) { Remove-Item "$model.tmp"; throw 'Model dosyasi eksik kopyalandi.' }
    Rename-Item "$model.tmp" 'model.gguf'
  }

  $server = Join-Path $program 'llama-server.exe'
  $key = Get-Content (Join-Path $root '.env') | Where-Object { $_ -like 'LLM_KEY=*' } | Select-Object -First 1
  if (-not $key) { throw '.env dosyasinda LLM_KEY yok.' }
  $env:LLAMA_API_KEY = $key.Substring(8)
  $arguments = @('--model', 'model.gguf', '--host', '127.0.0.1', '--port', '8020', '--ctx-size', '8192', '--parallel', '1', '--reasoning', 'off', '--no-webui', '--offline')
  $ErrorActionPreference = 'Continue'
  $devices = & $server --list-devices 2>&1 | ForEach-Object { "$_" }
  $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -ne 0) { throw 'Program calismadi. Microsoft Visual C++ Redistributable (x64) eksik olabilir.' }
  $devices | Out-File (Join-Path $folder 'devices.log') -Encoding ascii
  # A laptop also has the graphics of its processor. Without this the model could be split between the two
  $card = $devices | Where-Object { $_ -match '^\s*(\w+):.*NVIDIA' } | Select-Object -First 1
  if ($card -match '^\s*(\w+):') { $arguments += @('--device', $Matches[1]); Write-Host "Ekran karti: $($card.Trim())" }
  else { Write-Host 'NVIDIA karti bulunamadi, program kendisi seciyor.' }

  for ($try = 1; $try -le 3; $try++) {
    Write-Host 'Yapay zeka hazirlaniyor (yaklasik bir dakika)...'
    $process = Start-Process -FilePath $server -ArgumentList $arguments -WorkingDirectory $folder -NoNewWindow -PassThru -RedirectStandardError $log -RedirectStandardOutput "$log.out"
    Set-Content $pidFile @($PID, $process.Id)
    Prepare-Card $process
    if (-not $process.HasExited) { Write-Host 'Yapay zeka hazir. Bu pencereyi kapatmayin.' }
    $process.WaitForExit()
    Write-Host 'Durdu. Son satirlar:'
    Get-Content $log -Tail 15
    Start-Sleep -Seconds 5
  }
  throw 'Yapay zeka uc kez durdu.'
}
catch {
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  Write-Host ''
  Write-Host "HATA: $($_.Exception.Message)"
  Write-Host 'Bu pencerenin ekran goruntusunu gonderin.'
  if ([Environment]::UserInteractive -and -not $env:COLOPHON_TEST) { Read-Host 'Kapatmak icin Enter' }
  exit 1
}
