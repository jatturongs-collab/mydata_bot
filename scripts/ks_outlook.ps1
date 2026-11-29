#Requires -Version 5.1
<#
.SYNOPSIS
    Kasikorn Securities (KS) research emails in Outlook, for fetch_broker.py --step email. Ported 2026-11-16 from
    C:\ai\script\fetch_email\fetch_ks.ps1. This script makes NO decisions: Python picks the emails, publishes the
    PDFs, and asks for a delete only after every PDF of that email is safely in the lake.
.DESCRIPTION
    -Mode list                      one JSON line per KS email in the Inbox: entry_id, subject, received, pdfs
    -Mode save   -Ids <file> -OutDir <dir>   save the PDF attachments of those emails to <dir>\<n>\ (one JSON line each)
    -Mode delete -Ids <file>        Delete() those emails (Outlook moves them to Deleted Items; recoverable)
    <file> holds one Outlook EntryID per line.
#>
[CmdletBinding()]
param (
    [Parameter(Mandatory = $true)][ValidateSet("list", "save", "delete")][string]$Mode,
    [string]$Ids = "",
    [string]$OutDir = "",
    [int]$Limit = 0
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

function Out-Json($obj) { [Console]::WriteLine(($obj | ConvertTo-Json -Compress -Depth 4)) }

function Test-Kasikorn($item) {
    $addr = ""; $name = ""
    try { $addr = [string]$item.SenderEmailAddress } catch {}
    try { $name = [string]$item.SenderName } catch {}
    return ($addr -like "*kasikornsecurities.com*") -or ($name -like "*KSecurities*")
}

try {
    $outlook = [System.Runtime.InteropServices.Marshal]::GetActiveObject("Outlook.Application")
} catch {
    $outlook = New-Object -ComObject Outlook.Application
}
if (-not $outlook) { Write-Error "Outlook is not available"; exit 1 }
$ns = $outlook.GetNamespace("MAPI")

if ($Mode -eq "list") {
    $items = $ns.GetDefaultFolder(6).Items      # 6 = Inbox
    $n = 0
    for ($i = $items.Count; $i -ge 1; $i--) {
        if ($Limit -gt 0 -and $n -ge $Limit) { break }
        $it = $items.Item($i)
        if (-not $it -or -not (Test-Kasikorn $it)) { continue }
        $subject = [string]$it.Subject
        if ($subject -notmatch "^\s*KS\s*:") { continue }
        $pdfs = @()
        for ($a = 1; $a -le $it.Attachments.Count; $a++) {
            $fn = [string]$it.Attachments.Item($a).FileName
            if ($fn -match "(?i)\.pdf$") { $pdfs += $fn }
        }
        $n++
        Out-Json @{ entry_id = $it.EntryID; subject = $subject; received = $it.ReceivedTime.ToString("yyyy-MM-dd"); pdfs = $pdfs }
    }
    exit 0
}

if (-not $Ids -or -not (Test-Path $Ids)) { Write-Error "-Ids <file> is required for $Mode"; exit 1 }
$entryIds = Get-Content $Ids -Encoding UTF8 | Where-Object { $_.Trim() }
$k = 0
foreach ($line in $entryIds) {
    $k++
    $id = ([string]$line).Trim()        # Get-Content adds PSPath etc.; a plain string keeps the JSON a plain value
    try {
        $it = $ns.GetItemFromID($id)
        if (-not (Test-Kasikorn $it)) { Out-Json @{ entry_id = $id; ok = $false; error = "not a Kasikorn email" }; continue }
        if ($Mode -eq "save") {
            $dir = Join-Path $OutDir ([string]$k)
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
            $saved = @()
            for ($a = 1; $a -le $it.Attachments.Count; $a++) {
                $att = $it.Attachments.Item($a)
                $fn = [string]$att.FileName
                if ($fn -notmatch "(?i)\.pdf$") { continue }
                foreach ($c in [System.IO.Path]::GetInvalidFileNameChars()) { $fn = $fn.Replace($c, "_") }
                $p = Join-Path $dir $fn
                $att.SaveAsFile($p)
                $saved += $p
            }
            Out-Json @{ entry_id = $id; ok = $true; files = $saved }
        } else {
            $it.Delete()
            Out-Json @{ entry_id = $id; ok = $true }
        }
    } catch {
        Out-Json @{ entry_id = $id; ok = $false; error = $_.Exception.Message }
    }
}
exit 0
