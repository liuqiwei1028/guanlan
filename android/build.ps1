param([switch]$NewSigningKey,[switch]$Preview)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { $python = 'python' }
if (!$Preview) {
    $folder=Join-Path $env:LOCALAPPDATA 'GuanlanSigning'
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $secret=Join-Path $folder 'password.dpapi'
    $key=Join-Path $folder 'release.p12'
    if (!(Test-Path -LiteralPath $key) -and !$NewSigningKey) {
        throw 'Missing original signing key. See README.md. For a separate installation only, use -NewSigningKey.'
    }
    if (!(Test-Path -LiteralPath $secret)) {
        if (Test-Path -LiteralPath $key) { throw 'Missing local key password. Restore the signing setup.' }
        $bytes=New-Object byte[] 36
        $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $pass=ConvertTo-SecureString -String ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
        ConvertFrom-SecureString -SecureString $pass | Set-Content -LiteralPath $secret
    } else {
        $pass=ConvertTo-SecureString (Get-Content -LiteralPath $secret)
    }
}
if (!(Test-Path -LiteralPath '.tools\deps\flask')) {
    & $python -m pip install --target .tools\deps --no-compile --only-binary=:all: -r requirements.txt
    if ($LASTEXITCODE) { throw 'Dependency installation failed' }
}
& $python -X utf8 fetch.py
if ($LASTEXITCODE) { throw 'Missing Android runtime' }
try {
    if ($Preview) { $env:GL_DEBUG='1' } else {
        if ($NewSigningKey) { $env:GL_NEW_KEY='1' }
        $env:GL_SIGN=[System.Net.NetworkCredential]::new('', $pass).Password
    }
    & $python -X utf8 build.py
    if ($LASTEXITCODE) { throw 'APK build failed' }
} finally {
    Remove-Item Env:\GL_DEBUG -ErrorAction SilentlyContinue
    Remove-Item Env:\GL_SIGN -ErrorAction SilentlyContinue
    Remove-Item Env:\GL_NEW_KEY -ErrorAction SilentlyContinue
}
