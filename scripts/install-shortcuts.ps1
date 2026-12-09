<#
.SYNOPSIS
    Adds "Whitepages Lookup" to the Start menu and the desktop for the current user.

.DESCRIPTION
    Run this once on each computer, after the setup steps in the README
    (venv created, `pip install -e .` done, .env filled in). No admin rights needed.
    Run it again if the project folder is moved.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1
    powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1 -NoDesktop
    powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1 -Remove
#>
param(
    [switch]$NoDesktop,  # Start menu only
    [switch]$Remove      # delete the shortcuts this script made
)

$ErrorActionPreference = "Stop"
$Name = "Whitepages Lookup"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$Exe = Join-Path $ProjectDir ".venv\Scripts\wp-scrape-ui.exe"
$Icon = Join-Path $ProjectDir "src\whitepages_scraper\assets\app.ico"

$Targets = @([Environment]::GetFolderPath("Programs"))   # Start menu (this user)
if (-not $NoDesktop) { $Targets += [Environment]::GetFolderPath("Desktop") }
$Links = $Targets | ForEach-Object { Join-Path $_ "$Name.lnk" }

if ($Remove) {
    foreach ($link in $Links) {
        if (Test-Path $link) { Remove-Item $link; Write-Host "Removed $link" }
    }
    exit 0
}

if (-not (Test-Path $Exe)) {
    Write-Error ("Can't find $Exe.`nSet the program up first (in $ProjectDir):`n" +
                 "  python -m venv .venv`n  .venv\Scripts\Activate.ps1`n  pip install -e .")
}
if (-not (Test-Path (Join-Path $ProjectDir ".env"))) {
    Write-Warning "No .env file in $ProjectDir yet. The window will open, but lookups need it (copy .env.example to .env and fill it in)."
}

$shell = New-Object -ComObject WScript.Shell
foreach ($link in $Links) {
    $shortcut = $shell.CreateShortcut($link)
    $shortcut.TargetPath = $Exe
    $shortcut.WorkingDirectory = $ProjectDir
    $shortcut.Description = "Look up who lives at an address"
    if (Test-Path $Icon) { $shortcut.IconLocation = "$Icon,0" }
    $shortcut.Save()
    Write-Host "Created $link"
}
Write-Host "`nDone. Open '$Name' from the Start menu$(if (-not $NoDesktop) { ' or the desktop' })."
