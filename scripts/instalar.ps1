# Instala o comando `pitagoras` no Windows e registra "Pitágoras" no Menu
# Iniciar -- equivalente Windows de scripts/instalar.sh.
#
# NAO TESTADO em uma maquina Windows de verdade -- escrito a partir da
# documentacao oficial da Microsoft (WScript.Shell para o atalho .lnk,
# System.Drawing para gerar o icone a partir do PNG, e a variavel de PATH
# por usuario via [Environment]::SetEnvironmentVariable). Reporte qualquer
# problema encontrado -- em especial a geracao do .lnk e do .ico, que sao os
# trechos mais especificos de Windows e mais dificeis de acertar sem testar.
#
# Integracoes com um ambiente especifico (Waybar/Hyprland) sao exclusivas de
# Linux e nao existem aqui -- o painel web e o comando ja funcionam sozinhos.
$ErrorActionPreference = 'Stop'

$Raiz = Split-Path -Parent $PSScriptRoot
$BinDir = Join-Path $env:LOCALAPPDATA 'pitagoras\bin'
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Write-Host "instalando o comando pitagoras a partir de $Raiz"

# --------------------------------------------------------------- comando
$Template = Get-Content (Join-Path $Raiz 'scripts\gastos.cmd') -Raw
$Template = $Template.Replace('__GASTOS_RAIZ__', $Raiz)
Set-Content -Path (Join-Path $BinDir 'pitagoras.cmd') -Value $Template -Encoding ASCII
Write-Host "  comando: $BinDir\pitagoras.cmd"

$UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($UserPath -notlike "*$BinDir*") {
    [Environment]::SetEnvironmentVariable('Path', "$UserPath;$BinDir", 'User')
    Write-Host "  PATH: $BinDir adicionado (abra um terminal novo para valer)"
} else {
    Write-Host "  PATH: $BinDir ja estava presente"
}

# --------------------------------------------- entrada no Menu Iniciar
$StartMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$LnkPath = Join-Path $StartMenu 'Pitágoras.lnk'
$PainelScript = Join-Path $Raiz 'scripts\gastos-painel.ps1'

# .lnk nao aceita PNG direto como icone -- gera um .ico de uma imagem so a
# partir do PNG existente (tecnica padrao: Bitmap -> Icon.FromHandle ->
# Save). Se falhar por qualquer motivo, o atalho ainda e criado, so sem
# icone customizado -- preferi isso a travar a instalacao inteira por causa
# de um detalhe cosmetico.
$IconPath = Join-Path $BinDir 'pitagoras.ico'
try {
    Add-Type -AssemblyName System.Drawing
    $png = Join-Path $Raiz 'scripts\gastos-pitagoras.png'
    $bmp = [System.Drawing.Bitmap]::FromFile($png)
    $icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
    $fs = [System.IO.FileStream]::new($IconPath, [System.IO.FileMode]::Create)
    $icon.Save($fs)
    $fs.Close()
    $bmp.Dispose()
} catch {
    Write-Host "  aviso: nao consegui gerar o icone (.ico) -- atalho fica com o icone padrao"
    $IconPath = $null
}

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($LnkPath)
$Shortcut.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$Shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PainelScript`""
$Shortcut.WorkingDirectory = $Raiz
$Shortcut.Description = 'Gastos por ciclo de fatura, com painel local'
if ($IconPath -and (Test-Path $IconPath)) { $Shortcut.IconLocation = $IconPath }
$Shortcut.Save()
Write-Host "  menu: $LnkPath"

Write-Host ''
Write-Host 'pronto. abra um terminal novo e confira com: pitagoras resumo'
Write-Host '"Pitágoras" ja aparece no Menu Iniciar'
