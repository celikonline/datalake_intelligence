# Tam yığını hazırlar: eksik sırları .env'e üretir, imajları kurar, servisleri açar.
# Tekrar çalıştırmak güvenlidir; dolu değerlere dokunmaz.
param([switch]$SadeceAyar)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$path = "$PWD\.env"
$text = [IO.File]::ReadAllText($path)
function Set-Default($name, $value) {
    if ($script:text -match "(?m)^$name=[^\r\n]+") { return }
    $script:text = [regex]::Replace($script:text, "(?m)^$name=\r?\n?", '')
    $script:text = $script:text.TrimEnd() + "`n$name=$value`n"
}
function New-Secret { $b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') }) }
Set-Default 'COMPOSE_FILE' 'docker-compose.yml;docker-compose.full.yml'
Set-Default 'COMPOSE_PATH_SEPARATOR' ';'
foreach ($n in 'POSTGRES_PASSWORD', 'CDC_PASSWORD', 'SOURCE_PASSWORD', 'AIRFLOW_DB_PASSWORD', 'AIRFLOW_ADMIN_PASSWORD', 'AIRFLOW_JWT_SECRET', 'LAKE_SERVICE_KEY', 'SERVING_KEY') { Set-Default $n (New-Secret) }
[IO.File]::WriteAllText($path, $text)
if ($SadeceAyar) { return }

# PowerShell 5.1 docker'ın stderr ilerleme satırlarını hata sayar; başarı çıkış koduyla denetlenir.
$ErrorActionPreference = 'Continue'
function Invoke-Docker { & docker @args; if ($LASTEXITCODE) { throw "docker $($args -join ' ') başarısız" } }
Invoke-Docker compose --profile ml build
Invoke-Docker build -q -f ml/Dockerfile --target serve -t dinteligence-serve:latest .
Invoke-Docker compose up -d k3s ollama
# K3s kendi imaj deposunu kullanır; model servisi imajı oraya aktarılır.
for ($i = 0; $i -lt 60; $i++) { docker compose exec -T k3s kubectl get --raw=/readyz *> $null; if (-not $LASTEXITCODE) { break }; Start-Sleep 3 }
# PowerShell boruları ikili veriyi bozar; aktarım cmd üzerinden yapılır.
cmd /c "docker save dinteligence-serve:latest | docker compose exec -T k3s ctr images import -"
if ($LASTEXITCODE) { throw 'Model servisi imajı K3s içine aktarılamadı' }
foreach ($m in 'qwen3:1.7b', 'embeddinggemma') { Invoke-Docker compose exec -T ollama ollama pull $m }
& "$PSScriptRoot\stack.ps1" -Mod gunluk
