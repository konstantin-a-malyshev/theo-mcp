# Restart-ClaudeDesktop.ps1
#
# Claude Desktop is installed here as a Store/MSIX package
# (C:\Program Files\WindowsApps\Claude_*), so it must be launched through
# the Apps Folder by its AUMID, not by running the .exe directly.
# The old hard-coded C:\Users\<user>\AppData\Local\AnthropicClaude\claude.exe
# path only exists for the legacy per-user installer, kept below as a fallback.

$aumid = "Claude_pzs8sxrjxfjjc!Claude"
$legacyPath = Join-Path $env:LOCALAPPDATA "AnthropicClaude\claude.exe"

# 1. Stop all Claude Desktop processes (main + child processes)
Get-Process -Name "Claude" -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2

# 2. Start Claude Desktop again
$installed = Get-AppxPackage -Name "Claude" -ErrorAction SilentlyContinue

if ($installed) {
    Start-Process "shell:AppsFolder\$aumid"
} elseif (Test-Path $legacyPath) {
    Start-Process $legacyPath
} else {
    Write-Error "Claude Desktop not found (no 'Claude' Appx package and no $legacyPath)"
}
