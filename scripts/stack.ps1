# Bellek sınırlı bilgisayarda çalışma modu seçer. Veri silinmez.
#   gunluk : veri hattı + Airflow + yerel AI (Ollama)
#   ml     : veri hattı + Airflow + Spark, MLflow, K3s (Ollama kapalı)
#   tam    : hepsi birden; Docker'a en az 12 GB bellek ayrılmışsa kullanın
#   kapat  : hepsini durdurur
param([ValidateSet('gunluk', 'ml', 'tam', 'kapat')][string]$Mod = 'gunluk')
Set-Location (Split-Path $PSScriptRoot)
switch ($Mod) {
    # Önce kapatılır, sonra açılır: iki grup bir an bile birlikte çalışmaz.
    'gunluk' { docker compose --profile ml stop spark mlflow k3s; docker compose up -d --no-build }
    'ml'     { docker compose stop ollama; docker compose --profile ml up -d --no-build --scale ollama=0 }
    'tam'    { docker compose --profile ml up -d --no-build }
    'kapat'  { docker compose --profile ml stop }
}
if ($LASTEXITCODE) { Write-Host 'Mod değiştirilemedi; yukarıdaki hataya bakın.' -ForegroundColor Red; exit 1 }
docker compose --profile ml ps --format 'table {{.Name}}\t{{.Status}}'