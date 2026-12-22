<#
.SYNOPSIS
Updates an installed host client silently and checks that it is reachable again.

.DESCRIPTION
For an RMM. Runs as SYSTEM in 64-bit PowerShell 5.1 or later. See "Updating
hosts" in res/custom/README.md.

Exit codes: 0 updated or already up to date, 1 failed, 2 a remote session is
active, try again later.

.EXAMPLE
.\update-host.ps1 -Installer .\LopaurHost.exe -Sha256 <hash of LopaurHost.exe>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Installer,
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$Sha256,
    [ValidatePattern('^[A-Za-z][A-Za-z0-9_-]{0,31}$')][string]$Name = 'LopaurHost',
    # Update even if a session is active or this build is already installed.
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$InstallTimeoutSeconds = 300
$StartTimeoutSeconds = 90

$uninstallKey = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$Name"
# The version stays the same between two builds of one RustDesk version, so the
# hash of the last installed exe is remembered instead. The build date shows
# whether another build was installed by hand since.
$stateKey = "HKLM:\SOFTWARE\$Name-Update"
$configFile = "$env:SystemRoot\ServiceProfiles\LocalService\AppData\Roaming\$Name\config\$Name.toml"

function Write-Log([string]$Text) {
    Write-Output ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Text)
}

function Get-RegistryValue([string]$Key, [string]$Value) {
    $item = Get-ItemProperty -LiteralPath $Key -ErrorAction SilentlyContinue
    if ($item -and $item.PSObject.Properties[$Value]) { [string]$item.$Value } else { '' }
}

function Get-InstalledExe {
    $folder = Get-RegistryValue $uninstallKey 'InstallLocation'
    if (-not $folder) { return '' }
    $exe = Join-Path $folder "$Name.exe"
    if (Test-Path -LiteralPath $exe -PathType Leaf) { $exe } else { '' }
}

function Test-ClientProcess([string]$Argument) {
    $found = @(Get-CimInstance Win32_Process -Filter "Name = '$Name.exe'" |
            Where-Object { $_.CommandLine -and $_.CommandLine -match "\s$Argument(\s|$)" })
    $found.Count -gt 0
}

function Get-ClientId([string]$Exe) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.Arguments = '--get-id'
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $output = $process.StandardOutput.ReadToEndAsync()
    if (-not $process.WaitForExit(20000)) {
        $process.Kill()
        return ''
    }
    if (-not $output.Wait(5000)) { return '' }
    $lines = @($output.Result -split '\r?\n' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($lines.Count -gt 0) { $lines[-1] } else { '' }
}

function Test-PasswordSet {
    (Test-Path -LiteralPath $configFile) -and
    [bool](Select-String -LiteralPath $configFile -Pattern '^\s*password\s*=\s*[''"].+[''"]' -Quiet)
}

function Test-FilesInstalled([string]$Folder) {
    # The exe unpacks into this folder and copies its files from there.
    $source = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) $Name
    foreach ($file in "$Name.exe", 'librustdesk.dll', 'custom.txt') {
        $from = Join-Path $source $file
        $to = Join-Path $Folder $file
        if (-not (Test-Path -LiteralPath $from) -or -not (Test-Path -LiteralPath $to)) { return $false }
        if ((Get-FileHash -LiteralPath $from).Hash -ne (Get-FileHash -LiteralPath $to).Hash) { return $false }
    }
    $true
}

function Install-Client([string]$Exe) {
    # The exe only unpacks and starts the real installer, then exits. Do not use
    # -Wait: it would also wait for the tray process, which keeps running.
    $process = Start-Process -FilePath $Exe -ArgumentList '--silent-install' -PassThru
    if (-not $process.WaitForExit($InstallTimeoutSeconds * 1000)) { throw 'The installer did not finish unpacking' }
    $deadline = (Get-Date).AddSeconds($InstallTimeoutSeconds)
    while (Test-ClientProcess '--silent-install') {
        if ((Get-Date) -gt $deadline) { throw 'The installer did not finish' }
        Start-Sleep -Seconds 2
    }
}

function Test-Client {
    $exe = Get-InstalledExe
    if (-not $exe) { return "$Name is not installed" }
    if (-not (Test-FilesInstalled (Split-Path -Parent $exe))) { return 'the new files are not in the install folder' }
    $deadline = (Get-Date).AddSeconds($StartTimeoutSeconds)
    do {
        $service = Get-Service -Name $Name -ErrorAction SilentlyContinue
        if ($service -and $service.Status -eq 'Running' -and (Test-ClientProcess '--server')) { return '' }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    'the service is not running'
}

$workFolder = ''
try {
    if (-not [Environment]::Is64BitProcess) { throw 'Run this script in 64-bit PowerShell' }
    # For another user the installer could import that user's settings over those
    # of the service, with another ID or password.
    if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) { throw 'Run this script as SYSTEM' }

    $exe = Get-InstalledExe
    if (-not $exe) { throw "$Name is not installed, this script only updates" }

    if (-not $Force) {
        if ((Get-RegistryValue $stateKey 'Sha256') -eq $Sha256 -and
            (Get-RegistryValue $stateKey 'BuildDate') -eq (Get-RegistryValue $uninstallKey 'BuildDate')) {
            Write-Log 'This build is already installed'
            exit 0
        }
        # The connection window runs as long as someone is connected. It is
        # missing while nobody is signed in to Windows.
        if (Test-ClientProcess '--cm') {
            Write-Log 'A remote session is active, not updating now'
            exit 2
        }
    }

    # Only administrators can write below Program Files, so nobody can swap the
    # exe between the check and the start.
    $workFolder = Join-Path $env:ProgramFiles "$Name-Update-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $workFolder | Out-Null
    $setup = Join-Path $workFolder "$Name.exe"
    Copy-Item -LiteralPath $Installer -Destination $setup
    if ((Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $Sha256) {
        throw 'The SHA-256 of the installer does not match, nothing was changed'
    }

    $oldId = Get-ClientId $exe
    $hadPassword = Test-PasswordSet
    Write-Log ("Installed: {0}, build {1}, ID {2}" -f (Get-RegistryValue $uninstallKey 'DisplayVersion'),
        (Get-RegistryValue $uninstallKey 'BuildDate'), $oldId)
    if (-not $oldId) { Write-Log 'Warning: the old client did not report an ID, it cannot be compared' }
    if (-not $hadPassword) { Write-Log 'Warning: no permanent password is set, nobody can connect' }

    # The installer removes the old client first, so a failed copy would leave
    # the machine without one. One more try fixes a file that was still in use.
    $problem = ''
    foreach ($attempt in 1, 2) {
        Write-Log "Installing, attempt $attempt"
        Install-Client $setup
        $problem = Test-Client
        if (-not $problem) { break }
        Write-Log "Attempt ${attempt}: $problem"
    }
    if ($problem) { throw "Update failed, $problem" }

    $newId = Get-ClientId (Get-InstalledExe)
    if (-not $newId) { throw 'The updated client does not report an ID' }
    if ($oldId -and $newId -ne $oldId) { throw "The ID changed from $oldId to $newId" }
    if ($hadPassword -and -not (Test-PasswordSet)) { throw 'The permanent password is gone, set it again' }

    New-Item -Path $stateKey -Force | Out-Null
    Set-ItemProperty -LiteralPath $stateKey -Name 'Sha256' -Value $Sha256.ToUpperInvariant()
    Set-ItemProperty -LiteralPath $stateKey -Name 'BuildDate' -Value (Get-RegistryValue $uninstallKey 'BuildDate')
    Write-Log ("Updated: {0}, build {1}, ID {2}" -f (Get-RegistryValue $uninstallKey 'DisplayVersion'),
        (Get-RegistryValue $uninstallKey 'BuildDate'), $newId)
    exit 0
}
catch {
    Write-Log "Error: $($_.Exception.Message)"
    exit 1
}
finally {
    if ($workFolder -and (Test-Path -LiteralPath $workFolder)) {
        Remove-Item -LiteralPath $workFolder -Recurse -Force -ErrorAction SilentlyContinue
    }
}
