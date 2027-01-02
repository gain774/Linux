<#
  リモートゲーム環境セットアップ (Windows 10/11)
    メインPC : powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Role Host
    外出先PC : powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Role Client
  管理者として開いた PowerShell で実行してください。再実行しても問題ありません。
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Host', 'Client')]
    [string]$Role
)

$ErrorActionPreference = 'Stop'

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }

function Install-App($id) {
    winget list --id $id -e --accept-source-agreements | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Host "$id : インストール済み"; return }
    winget install --id $id -e --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "$id のインストールに失敗しました (code $LASTEXITCODE)" }
}

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw '管理者として PowerShell を開き直して実行してください。'
}
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw 'winget がありません。Microsoft Store で「アプリ インストーラー」を更新してください。'
}

Step 'アプリのインストール'
Install-App 'Tailscale.Tailscale'
if ($Role -eq 'Host') { Install-App 'ClassicOldSong.Apollo' }
else { Install-App 'MoonlightGameStreamingProject.Moonlight' }

Step 'Tailscale にログイン (2台とも同じアカウントを使用)'
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $ts)) { throw "$ts が見つかりません。" }
$state = (& $ts status --json | Out-String | ConvertFrom-Json).BackendState
if ($state -ne 'Running') {
    Write-Host 'ブラウザが開かない場合は、表示された URL を開いてください。'
    & $ts up
    if ($LASTEXITCODE -ne 0) { throw 'Tailscale のログインに失敗しました。' }
}

if ($Role -eq 'Host') {
    Step 'サインアウト中・再起動後も Tailscale を維持'
    & $ts set --unattended=true
    if ($LASTEXITCODE -ne 0) {
        Write-Warning '設定できませんでした。タスクトレイの Tailscale > Preferences > Run unattended を有効にしてください。'
    }

    Step 'AC 電源時のスリープ・休止を無効化'
    powercfg /change standby-timeout-ac 0
    powercfg /change hibernate-timeout-ac 0

    Step 'Apollo サービスの確認'
    $svc = Get-Service | Where-Object { $_.Name -match 'Apollo' -or $_.DisplayName -match 'Apollo' } | Select-Object -First 1
    if ($svc) {
        Set-Service -Name $svc.Name -StartupType Automatic
        if ($svc.Status -ne 'Running') { Start-Service -Name $svc.Name }
        Write-Host "$($svc.Name) : 自動起動・実行中"
    } else {
        Write-Warning 'Apollo サービスが見つかりません。PC を再起動して、もう一度実行してください。'
    }

    $ip = & $ts ip -4
    Write-Host "`n完了。Moonlight に追加する IP : $ip" -ForegroundColor Green
    Write-Host '次に開く画面で、Apollo のユーザー名とパスワードを作成してください。(証明書の警告は自分の PC なので続行可)'
    Start-Process 'https://localhost:47990'
} else {
    Step '接続できる端末'
    & $ts status
    Write-Host "`n完了。Moonlight を起動し、メインPC の IP (100.x.x.x) を追加してください。" -ForegroundColor Green
    Write-Host "経路の確認 : tailscale ping <メインPCのIP>  (via DERP と出続ける場合は中継で遅い)"
}
