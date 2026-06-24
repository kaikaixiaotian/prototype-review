# file_to_ascii.ps1
# Copy a file from any path (often containing CJK characters) to a pure-ASCII
# temporary path. Returns the ASCII destination path on stdout for the caller
# to consume.
#
# WHY: When a .ps1 script hardcodes a CJK path as a string literal, the file is
# saved UTF-8 but Windows PowerShell 5.x reads .ps1 as GBK, so the path mojibakes
# and FileNotFound errors. Passing the path as a PARAMETER avoids this (params
# arrive correctly encoded), and -LiteralPath handles special chars safely.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File file_to_ascii.ps1 -Source "D:\path\file.rp" [-DestDir "C:\temp"] [-Ext ".rp"]
# stdout: the copied ASCII path

param(
    [Parameter(Mandatory=$true)][string]$Source,
    [string]$DestDir = $env:TEMP,
    [string]$Ext
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $Source)) {
    Write-Error "Source not found: $Source"
    exit 1
}

if (-not (Test-Path -LiteralPath $DestDir)) {
    New-Item -ItemType Directory -Path $DestDir -Force | Out-Null
}

if (-not $Ext) { $Ext = [IO.Path]::GetExtension($Source) }
$asciiName = 'prproto_' + [guid]::NewGuid().ToString('N').Substring(0,12) + $Ext
$dest = Join-Path $DestDir $asciiName

Copy-Item -LiteralPath $Source -Destination $dest -Force
Write-Output $dest
