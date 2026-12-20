# Run locally only. This script never uploads or logs private key material.
param(
    [Parameter(Mandatory=$true)][ValidateSet('Export','Import')][string]$Mode,
    [Parameter(Mandatory=$true)][string]$File
)
$ErrorActionPreference='Stop'
$homeDir=Join-Path $env:LOCALAPPDATA 'GuanlanSigning'
$key=Join-Path $homeDir 'release.p12'
$secret=Join-Path $homeDir 'password.dpapi'
$portable=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($File)
if ([IO.Path]::GetExtension($portable) -ne '.p12') { throw 'Use a .p12 file.' }
$expected='9ad0619860ece6c505dfc101e0228632e7fca50e8c640d8439e03aedc800ad9b'
function Confirm-GuanlanCertificate([string]$path,[string]$variable) {
    $cert=[IO.Path]::GetTempFileName()
    try {
        keytool -exportcert -alias guanlan -keystore $path -storetype PKCS12 -storepass:env $variable -file $cert
        if ($LASTEXITCODE -ne 0) {throw 'Check your password and keystore.'}
        if ((Get-FileHash -LiteralPath $cert -Algorithm SHA256).Hash -ne $expected) {
            throw 'Certificate does not match the original 2.0.3 APK.'
        }
    } finally { Remove-Item -LiteralPath $cert -ErrorAction SilentlyContinue }
}
if ($Mode -eq 'Export') {
    if (Test-Path -LiteralPath $portable) {throw 'Choose an unused output file.'}
    $localPass=ConvertTo-SecureString (Get-Content -LiteralPath $secret)
    $from=$key
    $to=$portable
} else {
    if ((Test-Path -LiteralPath $secret) -or (Test-Path -LiteralPath $key)) {throw 'Local signing setup already exists. Nothing overwritten.'}
    if (!(Test-Path -LiteralPath $portable -PathType Leaf)) {throw 'Backup not found.'}
    New-Item -ItemType Directory -Path $homeDir -Force | Out-Null
    $bytes=New-Object byte[] 36
    $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
    try {$rng.GetBytes($bytes)} finally {$rng.Dispose()}
    $localPass=ConvertTo-SecureString -String ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
    $from=$portable
    $to=$key
}
$tmp=$to+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
try {
    $portablePass=Read-Host 'Backup password (16+ printable ASCII characters)' -AsSecureString
    $env:GL_BACKUP=[System.Net.NetworkCredential]::new('', $portablePass).Password
    if ($env:GL_BACKUP -cnotmatch '^[!-~]{16,}$') {throw 'Use at least 16 ASCII characters without spaces.'}
    $env:GL_LOCAL=[System.Net.NetworkCredential]::new('', $localPass).Password
    if ($Mode -eq 'Export') {
        $again=Read-Host 'Confirm backup password' -AsSecureString
        if ($env:GL_BACKUP -cne [System.Net.NetworkCredential]::new('', $again).Password) {throw 'Passwords differ.'}
        $srcVar='GL_LOCAL'
        $dstVar='GL_BACKUP'
    } else {
        $srcVar='GL_BACKUP'
        $dstVar='GL_LOCAL'
    }
    Confirm-GuanlanCertificate $from $srcVar
    keytool -importkeystore -srckeystore $from -srcstoretype PKCS12 -srcstorepass:env $srcVar -srcalias guanlan -destkeystore $tmp -deststoretype PKCS12 -deststorepass:env $dstVar -destkeypass:env $dstVar -noprompt
    if ($LASTEXITCODE -ne 0) {throw 'Key transfer failed.'}
    Confirm-GuanlanCertificate $tmp $dstVar
    [IO.File]::Move($tmp,$to)
    if ($Mode -eq 'Import') {
        ConvertFrom-SecureString -SecureString $localPass | Out-File -LiteralPath $secret -Encoding ascii -NoClobber
    }
    Write-Host 'Original signing certificate verified. Transfer complete.'
} finally {
    Remove-Item Env:\GL_LOCAL,Env:\GL_BACKUP -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $tmp) {Remove-Item -LiteralPath $tmp}
}
