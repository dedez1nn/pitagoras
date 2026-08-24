# Abre o painel no Windows: sobe o servidor local se ainda nao estiver de pe
# e abre uma janela dedicada do navegador (sem abas, sem barra de enderecos).
# Espelha scripts/gastos-painel.sh (Linux) -- mesma logica de reaproveitar
# um servidor ja rodando em vez de tentar subir outro por cima.
#
# NAO TESTADO em uma maquina Windows de verdade -- escrito a partir da
# documentacao oficial da Microsoft (PowerShell, Start-Process, o modo --app
# do Edge/Chrome). Reporte qualquer problema encontrado.

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

function Avisar($msg) {
    [System.Windows.Forms.MessageBox]::Show($msg, 'Pitágoras', 'OK', 'Error') | Out-Null
}

$GastosBin = Join-Path $env:LOCALAPPDATA 'pitagoras\bin\pitagoras.cmd'
if (-not (Test-Path $GastosBin)) {
    $cmd = Get-Command pitagoras -ErrorAction SilentlyContinue
    $GastosBin = if ($cmd) { $cmd.Source } else { $null }
}
if (-not $GastosBin) {
    Avisar 'pitagoras nao encontrado. Rode scripts\instalar.ps1 no repositorio.'
    exit 1
}

$Porta = if ($env:GASTOS_PORTA) { $env:GASTOS_PORTA } else { '8777' }
$Url = "http://127.0.0.1:$Porta"

function ServidorNoAr {
    try {
        $r = Invoke-WebRequest -Uri $Url -TimeoutSec 1 -UseBasicParsing
        return $r.StatusCode -eq 200
    } catch {
        return $false
    }
}

if (-not (ServidorNoAr)) {
    Start-Process -FilePath $GastosBin -ArgumentList "painel --porta $Porta --sem-navegador" `
        -WindowStyle Hidden
    $subiu = $false
    for ($i = 0; $i -lt 40; $i++) {
        if (ServidorNoAr) { $subiu = $true; break }
        Start-Sleep -Milliseconds 150
    }
    if (-not $subiu) {
        Avisar "o servidor nao subiu na porta $Porta"
        exit 1
    }
}

# msedge/chrome costumam estar registrados em "App Paths" no registro, o que
# deixa o Windows resolver o executavel mesmo sem estar no PATH -- por isso
# tenta pelo nome antes de qualquer coisa mais elaborada.
foreach ($nav in @('msedge.exe', 'chrome.exe')) {
    try {
        Start-Process -FilePath $nav -ArgumentList "--app=$Url" -ErrorAction Stop
        exit 0
    } catch {
        continue
    }
}

try {
    Start-Process $Url
    exit 0
} catch {
    Avisar "nenhum navegador encontrado para abrir $Url"
    exit 1
}
