$ErrorActionPreference = 'Stop'
if (!$env:GUANLAN_ACCOUNT_DIR) {
    $env:GUANLAN_ACCOUNT_DIR = Join-Path $HOME '.guanlan-accounts'
}
New-Item -ItemType Directory -Force -Path $env:GUANLAN_ACCOUNT_DIR | Out-Null
$keyFile = Join-Path $env:GUANLAN_ACCOUNT_DIR 'master.dpapi'
if (!$env:GUANLAN_ACCOUNT_KEY) {
    if (!(Test-Path -LiteralPath $keyFile)) {
        if (Test-Path -LiteralPath (Join-Path $env:GUANLAN_ACCOUNT_DIR 'accounts.sqlite3')) {
            throw 'Existing database. Restore GUANLAN_ACCOUNT_KEY or master.dpapi before starting.'
        }
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $key = [Convert]::ToBase64String($bytes).Replace('+','-').Replace('/','_')
        ConvertTo-SecureString $key -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -LiteralPath $keyFile
    }
    $protected = ConvertTo-SecureString (Get-Content -LiteralPath $keyFile)
    $env:GUANLAN_ACCOUNT_KEY = [System.Net.NetworkCredential]::new('', $protected).Password
}
if (!$env:GUANLAN_SMTP_HOST) { $env:GUANLAN_SMTP_HOST = Read-Host 'SMTP host' }
if (!$env:GUANLAN_SMTP_PORT) { $env:GUANLAN_SMTP_PORT = Read-Host 'SMTP port (465 SSL or 587 STARTTLS)' }
if (!$env:GUANLAN_SMTP_USER) { $env:GUANLAN_SMTP_USER = Read-Host 'SMTP email' }
if (!$env:GUANLAN_SMTP_PASSWORD) {
    $password = Read-Host 'SMTP app password' -AsSecureString
    $env:GUANLAN_SMTP_PASSWORD = [System.Net.NetworkCredential]::new('', $password).Password
}
try {
    Write-Host 'Guanlan account service on 127.0.0.1 port 8770. Press Ctrl+C to stop.'
    & (Join-Path $PSScriptRoot 'GuanlanAccounts.exe')
} finally {
    Remove-Item Env:\GUANLAN_ACCOUNT_KEY,Env:\GUANLAN_SMTP_PASSWORD -ErrorAction SilentlyContinue
}
