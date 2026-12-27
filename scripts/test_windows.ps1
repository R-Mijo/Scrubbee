# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
<#
Tests the finished zip file the way a user would, with the app cut off from the network.
Run it from the project folder, in an administrator window:

    powershell -ExecutionPolicy Bypass -File scripts\test_windows.ps1 dist\Scrubbee-1.0.0-windows-x64.zip

It changes Windows Firewall and the security log settings for the test, then puts them back.
#>
param([Parameter(Mandatory = $true)][string]$Zip, [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # The progress bar makes extracting very slow.
Set-StrictMode -Version Latest

function Get-Blocked([datetime]$Since, [string]$Program) {
    # Event 5157: Windows blocked a connection. The log names the program that tried.
    Start-Sleep -Seconds 2
    @(Get-WinEvent -FilterHashtable @{ LogName = 'Security'; Id = 5157; StartTime = $Since } -ErrorAction SilentlyContinue |
        ForEach-Object { $_.ToXml() } | Where-Object { $_ -match $Program })
}

function Invoke-Audit([string[]]$Arguments) {
    & auditpol.exe @Arguments | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not change the security log settings. Run this in an administrator window.' }
}

$Zip = (Resolve-Path $Zip).Path
$Build = Join-Path (Split-Path $PSScriptRoot) 'build'
$Folder = Join-Path $Build ("User's t" + [char]0xE9 + 'st folder')  # An apostrophe, spaces and an accent.
$Audit = Join-Path $Build 'audit-before.csv'
$Rule = 'Scrubbee offline test'
$Profiles = @(Get-NetFirewallProfile | Select-Object Name, Enabled)
New-Item -ItemType Directory -Force $Build | Out-Null
if (Test-Path -LiteralPath $Folder) { Remove-Item -LiteralPath $Folder -Recurse -Force }
Remove-Item -LiteralPath $Audit -ErrorAction SilentlyContinue
Invoke-Audit '/backup', "/file:$Audit"
try {
    Write-Host '== Extract the zip file'
    Expand-Archive -LiteralPath $Zip -DestinationPath $Folder
    $App = (Get-ChildItem -LiteralPath $Folder -Directory).FullName
    $Control = Join-Path $Folder 'control.exe'
    Copy-Item "$env:SystemRoot\System32\curl.exe" $Control

    Write-Host '== Block the app, and a control program, from the network'
    Set-NetFirewallProfile -All -Enabled True
    foreach ($Program in "$App\Scrubbee.exe", "$App\scrubbee-cli.exe", $Control) {
        New-NetFirewallRule -DisplayName $Rule -Direction Outbound -Action Block -Program $Program | Out-Null
    }
    # Filtering Platform Connection, by its ID because the name depends on the Windows language.
    Invoke-Audit '/set', '/subcategory:{0CCE9226-69AE-11D9-BED3-505054503030}', '/failure:enable'

    # The result below only means something if a real attempt is blocked and logged.
    $Start = Get-Date
    & $Control --silent --max-time 10 http://192.0.2.1/  # An address reserved for documentation.
    if ($LASTEXITCODE -eq 0) { throw 'The firewall did not block the control program.' }
    if (-not (Get-Blocked $Start 'control\.exe')) { throw 'Windows did not log the blocked control program.' }
    Write-Host 'ok      the control program was blocked and logged'

    Write-Host "`n== Use the app"
    $Start = Get-Date
    $Extension = @(Get-ChildItem (Split-Path $Zip) -Filter *.mcpb | ForEach-Object { $_.FullName })
    & $Python (Join-Path $PSScriptRoot 'smoke_windows.py') $App @Extension
    if ($LASTEXITCODE -ne 0) { throw 'The app did not pass.' }
    $Attempts = Get-Blocked $Start 'scrubbee(-cli)?\.exe'
    if ($Attempts) { throw "The app tried to use the network:`n$($Attempts -join "`n")" }
    Write-Host 'ok      the app did not try to use the network'
}
finally {
    Get-NetFirewallRule -DisplayName $Rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    foreach ($Before in $Profiles) { Set-NetFirewallProfile -Name $Before.Name -Enabled $Before.Enabled }
    Invoke-Audit '/restore', "/file:$Audit"
}
