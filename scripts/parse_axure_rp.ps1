# parse_axure_rp.ps1
# Parse Axure RP 9 prototype file (.rp) and extract readable strings
# (page names, field labels, annotations, sample copy in CJK or other languages).
#
# WHY THIS EXISTS: .rp is Axure's proprietary binary format. Regular tools
# (Read, text editors) return garbage. This script reverses the on-disk layout:
#   1. Header: 16 bytes, magic AC EF 09 00 (Axure 9)
#   2. JSON index follows: {"root":{"children":[...]}} with page GUIDs/offsets/version
#   3. Multiple GZIP blocks (magic 1F 8B 08), each decompressing to page/master data
#   4. Decompressed blocks use length-prefixed UTF-8 strings: [u32 LE len][utf8 bytes]
#      NOTE: CJK is stored as UTF-8, NOT UTF-16. Decode as UTF-8.
#   5. Most bytes are font/image binaries; the len-prefix + printability filter
#      cleanly isolates the text.
#
# IMPORTANT: This script is written in pure ASCII on purpose. Do NOT add Chinese
# comments/strings — Windows PowerShell 5.x reads .ps1 as GBK, which mangles
# UTF-8 Chinese into parse errors. All CJK content is read from the .rp data at
# runtime, never embedded in source.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File parse_axure_rp.ps1 -RpPath "C:\path\file.rp" [-OutFile out.txt]

param(
    [Parameter(Mandatory=$true)][string]$RpPath,
    [string]$OutFile,
    [ValidateSet("text","json")][string]$Format = "text"
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
# UTF-8 WITHOUT BOM for file writes. PowerShell 5's [Text.Encoding]::UTF8 emits a
# BOM, which breaks strict JSON consumers (Python json, jq, etc.) on the --format
# json path. Constructing UTF8Encoding($false) gives BOM-less UTF-8.
$Utf8NoBom = New-Object Text.UTF8Encoding($false)

if (-not (Test-Path -LiteralPath $RpPath)) {
    Write-Error "File not found: $RpPath"
    exit 1
}

$b = [IO.File]::ReadAllBytes($RpPath)
$fileLen = $b.Length

# ---- 1. Verify Axure magic ----
$isAxure = ($b[0] -eq 0xAC -and $b[1] -eq 0xEF -and $b[2] -eq 0x09)
$version = ''
$headEnd = [Math]::Min(2000, $b.Length - 1)
$headAsc = New-Object Text.StringBuilder
for ($k = 0; $k -le $headEnd; $k++) {
    $x = $b[$k]
    if ($x -ge 32 -and $x -le 126) { [void]$headAsc.Append([char]$x) } else { [void]$headAsc.Append(' ') }
}
$headStr = $headAsc.ToString()
if ($headStr -match '(\d+\.\d+\.\d+\.\d+)\.version') { $version = $matches[1] }

Write-Output "FileInfo: path=$RpPath size=$fileLen axure=$isAxure version=$version"
if (-not $isAxure) {
    Write-Warning "Magic bytes not AC EF 09 00 - may not be Axure RP 9. Attempting anyway."
}

# ---- 2. Locate all GZIP blocks (magic 1F 8B 08) ----
$gzipOffsets = New-Object System.Collections.Generic.List[int]
for ($i = 0; $i -le $b.Length - 3; $i++) {
    if ($b[$i] -eq 0x1F -and $b[$i+1] -eq 0x8B -and $b[$i+2] -eq 0x08) {
        [void]$gzipOffsets.Add($i)
    }
}
Write-Output "GzipBlocks: count=$($gzipOffsets.Count)"

# ---- 3. Decompress each gzip block ----
$decompressed = New-Object System.Collections.Generic.List[byte[]]
foreach ($off in $gzipOffsets) {
    try {
        $segment = $b[$off..($b.Length-1)]
        $ms = New-Object IO.MemoryStream(,$segment)
        $gz = New-Object IO.Compression.GZipStream($ms, [IO.Compression.CompressionMode]::Decompress)
        $out = New-Object IO.MemoryStream
        $buf = New-Object byte[] 65536
        while ($true) {
            $n = $gz.Read($buf, 0, $buf.Length)
            if ($n -le 0) { break }
            $out.Write($buf, 0, $n)
        }
        $gz.Close()
        [void]$decompressed.Add($out.ToArray())
    } catch {
        # a single failed block does not stop the rest
    }
}

# ---- 4. Extract length-prefixed UTF-8 strings from all decompressed blocks ----
# Format: [u32 LE length][utf8 bytes]. Accept bytes that are printable ASCII,
# whitespace (TAB/LF/CR), or UTF-8 continuation (0x80-0xFF).
# C1 hardening: MAX_STR_LEN raised from 500 to 2000. Axure rich-text fields
# (long annotations, multi-paragraph copy) can exceed 500 bytes; the original
# cap silently dropped them. 2000 covers all observed cases while still
# rejecting absurd length-prefix noise from binary font/image regions.
$MIN_STR_LEN = 2
$MAX_STR_LEN = 2000
# Step strategy (unified with .py in v0.3): on a successful match, advance past
# the whole string ($i += 4 + $len); on failure, advance one byte ($i += 1).
# The earlier "always $i += 1" loop produced many overlapping fragments because
# UTF-8 continuation bytes can coincidentally form valid length prefixes
# mid-string. Skipping matched spans gives cleaner, consistent cross-platform output.
$allStrs = New-Object System.Collections.Generic.List[string]
foreach ($blk in $decompressed) {
    $n = $blk.Length
    $i = 0
    while ($i -le $n - 5) {
        $len = $blk[$i] -bor ($blk[$i+1] -shl 8) -bor ($blk[$i+2] -shl 16) -bor ($blk[$i+3] -shl 24)
        if ($len -lt $MIN_STR_LEN -or $len -gt $MAX_STR_LEN -or ($i + 4 + $len) -gt $n) {
            $i += 1
            continue
        }
        $seg = $blk[($i+4)..($i+3+$len)]
        $ok = $true
        foreach ($x in $seg) {
            if ($x -ne 9 -and $x -ne 10 -and $x -ne 13 -and ($x -lt 32 -or $x -eq 127)) { $ok = $false; break }
        }
        if (-not $ok) { $i += 1; continue }
        try {
            $s = [Text.Encoding]::UTF8.GetString($seg).Trim()
        } catch { $i += 1; continue }
        if ($s.Length -ge $MIN_STR_LEN) { [void]$allStrs.Add($s) }
        $i += 4 + $len
    }
}

# ---- 5. Dedup; split into CJK-bearing vs latin/structural ----
$seen = New-Object 'System.Collections.Generic.HashSet[string]'
$cjk = New-Object System.Collections.Generic.List[string]
$eng = New-Object System.Collections.Generic.List[string]
foreach ($s in $allStrs) {
    if ($seen.Contains($s)) { continue }
    [void]$seen.Add($s)
    $hasCJK = $false
    foreach ($ch in $s.ToCharArray()) {
        $v = [int]$ch
        if (($v -ge 0x4E00 -and $v -le 0x9FFF) -or ($v -ge 0x3000 -and $v -le 0x303F) -or ($v -ge 0xFF00 -and $v -le 0xFFEF)) {
            $hasCJK = $true; break
        }
    }
    if ($hasCJK) { [void]$cjk.Add($s) } else { [void]$eng.Add($s) }
}

Write-Output "Extracted: total=$($allStrs.Count) cjk=$($cjk.Count) eng=$($eng.Count)"

# ---- 6. Emit report with Chinese labels ----
# Labels live in labels.zh.txt (UTF-8). The script source stays ASCII to dodge the
# PowerShell 5.x GBK-parse bug; Chinese is read from the labels file at runtime.
$labelsPath = Join-Path $PSScriptRoot 'labels.zh.txt'
$labels = @{}
if (Test-Path -LiteralPath $labelsPath) {
    # Read as UTF-8 explicitly (Get-Content -Encoding UTF8 is reliable on PS5 for BOM-less UTF-8)
    foreach ($line in Get-Content -LiteralPath $labelsPath -Encoding UTF8) {
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#')) { continue }
        $idx = $t.IndexOf('=')
        if ($idx -gt 0) {
            $key = $t.Substring(0, $idx).Trim()
            $val = $t.Substring($idx + 1)
            $labels[$key] = $val
        }
    }
}

# Helper: substitute {placeholders} in a label.
# C2 safety: use literal .Replace, NOT regex. Regex substitution mishandles
# replacement strings containing $ (e.g. C:\Users\$admin\...) or regex specials,
# which real file paths routinely contain. Literal replace has no such edge cases.
function Get-Label($key, $vars) {
    $v = $labels[$key]
    if ($null -eq $v) { return "[$key]" }
    if ($null -ne $vars) {
        foreach ($k in $vars.Keys) { $v = $v.Replace('{' + $k + '}', [string]$vars[$k]) }
    }
    return $v
}

# ---- 6. Render output (text or json) ----
# D7: structured JSON output for downstream tooling (Jira/Feishu import, diff, etc.).
# Both .ps1 and .py emit the SAME schema so consumers are platform-agnostic.
if ($Format -eq 'json') {
    $obj = [ordered]@{
        path        = $RpPath
        size        = $fileLen
        axure       = $isAxure
        version     = $version
        gzip_blocks = $gzipOffsets.Count
        total_strings = $allStrs.Count
        cjk_count   = $cjk.Count
        eng_count   = $eng.Count
        cjk         = $cjk
        eng         = $eng
    }
    $text = $obj | ConvertTo-Json -Depth 5
} else {
    $report = New-Object Text.StringBuilder
    [void]$report.AppendLine((Get-Label 'title'))
    [void]$report.AppendLine("")
    [void]$report.AppendLine((Get-Label 'source'   @{ source = $RpPath }))
    [void]$report.AppendLine((Get-Label 'size'     @{ size   = $fileLen }))
    [void]$report.AppendLine((Get-Label 'version'  @{ version = $version }))
    [void]$report.AppendLine((Get-Label 'gzipblocks' @{ count = $gzipOffsets.Count }))
    [void]$report.AppendLine((Get-Label 'strings'  @{ total = $allStrs.Count; cjk = $cjk.Count; eng = $eng.Count }))
    [void]$report.AppendLine("")
    [void]$report.AppendLine((Get-Label 'cjk_section'))
    [void]$report.AppendLine("")
    [void]$report.AppendLine('```')
    foreach ($s in $cjk) { [void]$report.AppendLine($s) }
    [void]$report.AppendLine('```')
    [void]$report.AppendLine("")
    [void]$report.AppendLine((Get-Label 'eng_section'))
    [void]$report.AppendLine("")
    [void]$report.AppendLine('```')
    foreach ($s in $eng) { [void]$report.AppendLine($s) }
    [void]$report.AppendLine('```')
    $text = $report.ToString()
}

# C1 hardening: default output path is TEMP, not beside the source .rp.
# The source path is often CJK and may have been routed through file_to_ascii.ps1,
# so writing next to it risks mojibake or polluting the user's folder. TEMP is
# always ASCII-safe and is where the caller already looks.
if (-not $OutFile) {
    $ext = if ($Format -eq 'json') { '.json' } else { '.txt' }
    $OutFile = Join-Path $env:TEMP ('prproto_out' + $ext)
}
[IO.File]::WriteAllText($OutFile, $text, $Utf8NoBom)
Write-Output (Get-Label 'written' @{ file = $OutFile })

# C1 hardening: clear downgrade hint when this does not look like Axure RP 9.
# Prevents silent "success" on non-Axure files (plain zip, Figma, etc.) where
# the gzip scan would still find spurious blocks and emit garbage.
if (-not $isAxure -and $cjk.Count -eq 0) {
    [Console]::Error.WriteLine("HINT: magic bytes are not AC EF 09 00 and no CJK text was found. This is likely not an Axure RP 9 file. Consider exporting the prototype as an Axure HTML package and using parse_axure_html.py instead.")
}
