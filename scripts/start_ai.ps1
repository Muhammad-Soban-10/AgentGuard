$main=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $main
if (!(Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
$ErrorActionPreference='Stop'
$dir=Join-Path $main 'data/models'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$file=Join-Path $dir 'qwen2.5-0.5b-instruct-q4_k_m.gguf'
$hash='74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db'
if (!(Test-Path -LiteralPath $file)) {
  curl.exe -fsSL --retry 3 --connect-timeout 25 -C - -o "$file.partial" 'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf'
  if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath "$file.partial").Hash -ne $hash) { throw 'Model download or checksum verification failed.' }
  Rename-Item -LiteralPath "$file.partial" -NewName 'qwen2.5-0.5b-instruct-q4_k_m.gguf'
}
if ((Get-FileHash -LiteralPath $file).Hash -ne $hash) { throw 'Invalid model checksum' }
Write-Output 'Qwen model verified'
if (!(Test-Path -LiteralPath 'data/model.env')) {
  $bytes=New-Object byte[] 32
  $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
  "MODEL_GATEWAY_TOKEN=$([Convert]::ToBase64String($bytes))" | Set-Content -LiteralPath 'data/model.env' -Encoding ascii
}
docker compose --profile ai up -d --build --wait
if ($LASTEXITCODE -ne 0) { throw 'Could not start AgentGuard. Check Docker Desktop and docker compose logs.' }
Write-Output 'Open http://localhost:5173/knowledge and sign in as the local demo admin.'
