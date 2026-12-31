[CmdletBinding(DefaultParameterSetName='Initialize')]
param(
    [Parameter(Mandatory,ParameterSetName='Initialize')][switch]$Initialize,
    [Parameter(Mandatory,ParameterSetName='Approve')][string]$Candidate,
    [Parameter(Mandatory,ParameterSetName='Approve')][switch]$ApproveReviewedInternalBuild,
    [Parameter(Mandatory)][string]$Authority
)
$ErrorActionPreference = 'Stop'
$authorityPath = [IO.Path]::GetFullPath($Authority)
$private = Join-Path $authorityPath 'private.xml'
$public = Join-Path $authorityPath 'public.pem'
$rsa = [Security.Cryptography.RSA]::Create(3072)
try {
    if ($Initialize) {
        if ((Test-Path -LiteralPath $private) -or (Test-Path -LiteralPath $public)) { throw 'Review authority already exists.' }
        New-Item -ItemType Directory -Path $authorityPath -Force | Out-Null
        [IO.File]::WriteAllText($private,$rsa.ToXmlString($true))
        [IO.File]::WriteAllText($public,$rsa.ExportSubjectPublicKeyInfoPem())
        return
    }
    if (!$ApproveReviewedInternalBuild) { throw 'Explicit review approval is required.' }
    $candidatePath = [IO.Path]::GetFullPath($Candidate)
    $body = [IO.File]::ReadAllBytes($candidatePath)
    $data = [Text.Encoding]::UTF8.GetString($body) | ConvertFrom-Json
    if ($data.channel -ne 'development' -or $data.version -cnotmatch '\A(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}-(?:alpha|beta|rc)\.(?:0|[1-9][0-9]{0,5})\z' -or
        $data.package -cne "DarkSc0rStudio-$($data.version)-win-x64.zip") { throw 'Invalid internal development candidate.' }
    if ($data.notes.StartsWith('DRAFT FOR REVIEW',[StringComparison]::Ordinal)) { throw 'Review and replace generated release notes before approving this candidate.' }
    $archive = Join-Path (Split-Path -Parent $candidatePath) $data.package
    if ((Get-Item -LiteralPath $archive).Length -ne $data.bytes -or
        (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -cne $data.sha256) {
        throw 'The package does not match the reviewed candidate.'
    }
    $rsa.FromXmlString([IO.File]::ReadAllText($private))
    $signature = $rsa.SignData($body,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pss)
    $envelope = @{payload=[Convert]::ToBase64String($body);signature=[Convert]::ToBase64String($signature)} | ConvertTo-Json
    $destination = Join-Path (Split-Path -Parent $candidatePath) "$($data.version).manifest.json"
    $file = [IO.File]::Open($destination,[IO.FileMode]::CreateNew)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($envelope)
        $file.Write($bytes,0,$bytes.Length)
    } finally { $file.Dispose() }
    Get-Item -LiteralPath $destination | Select-Object -ExpandProperty Name
} finally { $rsa.Dispose() }
