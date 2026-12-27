# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
<#
Builds the Windows app and puts it in one zip file. Run it from the project folder:

    powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1

It needs 64-bit Python 3.14 and an internet connection. Only the build goes online, never the app.
Results: dist\Scrubbee-<version>-windows-x64.zip, and dist\Scrubbee-<version>-for-Claude.mcpb
#>
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Invoke-Step([string]$Step, [scriptblock]$Command) {
    Write-Host "`n== $Step"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit code $LASTEXITCODE)." }
}

$OldPath = $env:PATH
Push-Location (Split-Path $PSScriptRoot)
try {
    # Older versions include an older XML parser, and the pinned packages are built for 3.14.
    Invoke-Step 'Check Python (64-bit, 3.14.11 or a later 3.14)' {
        & $Python -c "import struct, sys; print(sys.version); sys.exit(not (struct.calcsize('P') == 8 and (3, 14, 11) <= sys.version_info < (3, 15)))"
    }
    Invoke-Step 'Create a separate Python environment' { & $Python -m venv --clear build\venv }
    $Python = Join-Path (Get-Location) 'build\venv\Scripts\python.exe'
    Invoke-Step 'Install the pinned packages' {
        & $Python -m pip install --disable-pip-version-check --require-hashes --only-binary :all: -r scripts\requirements-windows.lock
    }
    Invoke-Step 'Run every test with the real name model, none skipped' {
        & $Python -c "import sys, unittest; result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover('tests')); sys.exit(not result.wasSuccessful() or bool(result.skipped))"
    }

    # PyInstaller copies Microsoft's C++ libraries from the first folder on PATH that has them.
    # Take them from Windows, not from an older copy that belongs to some other program.
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    Invoke-Step 'Build the app' {
        & $Python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller scripts\scrubbee.spec
    }

    $Version = & $Python -c "import scrubbee; print(scrubbee.__version__)"
    $Name = "Scrubbee-$Version"
    $App = Join-Path (Get-Location) "dist\$Name"
    # Notepad opens these only with .txt at the end.
    Copy-Item LICENSE (Join-Path $App 'LICENSE.txt')
    Copy-Item NOTICE (Join-Path $App 'NOTICE.txt')
    Copy-Item THIRD_PARTY_LICENSES.txt $App
    # Windows often stops at 260 characters. This leaves over 100 for the folder that a user picks.
    $Files = @(Get-ChildItem $App -Recurse -File)
    $Longest = ($Files | ForEach-Object { $_.FullName.Length - (Split-Path $App).Length - 1 } | Measure-Object -Maximum).Maximum
    if ($Longest -gt 150) { throw "The longest file path in the app has $Longest characters. The limit is 150." }

    Write-Host "`n== What is inside"
    Get-ChildItem $App, "$App\_internal" | ForEach-Object {
        $Bytes = (Get-ChildItem $_.FullName -Recurse -File | Measure-Object Length -Sum).Sum
        '{0,8:N2} MB  {1}' -f ($Bytes / 1MB), $_.FullName.Substring($App.Length + 1)
    }

    $Zip = "$App-windows-x64.zip"
    Invoke-Step 'Make the zip file' {
        & $Python -c "import shutil, sys; shutil.make_archive('dist/' + sys.argv[1] + '-windows-x64', 'zip', 'dist', sys.argv[1])" $Name
    }
    Invoke-Step 'Make the extension for Claude' { & $Python scripts\build_extension.py $App }
    $Size = ($Files | Measure-Object Length -Sum).Sum
    Write-Host ("`n{0} files, {1:N0} MB. Zip file: {2:N0} MB. Longest path: {3} characters." -f $Files.Count, ($Size / 1MB), ((Get-Item $Zip).Length / 1MB), $Longest)
    Write-Host "SHA-256: $((Get-FileHash $Zip -Algorithm SHA256).Hash)"
    Write-Host $Zip
}
finally {
    $env:PATH = $OldPath
    Pop-Location
}
