param(
    [Parameter(Mandatory)][string]$PythonPath,
    [Parameter(Mandatory)][string]$ScratchRoot
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/windows_offline.ps1"

# Stand-ins for the firewall cmdlets. The developer's firewall is untouched.
function New-NetFirewallRule {
    param($Name, $DisplayName, $Group, $Program, $Direction, $Action, $Profile)
    if ($Program -isnot [string]) { throw 'Expected one program path' }
    $rulesByName[$Name] = [pscustomobject]@{
        Name = $Name; Program = $Program; Direction = $Direction; Action = $Action
        Profile = $Profile; Enabled = if ($caseName -eq 'inactive') { 'False' } else { 'True' }
    }
}
function Get-NetFirewallProfile {
    param($PolicyStore)
    foreach ($profile in 'Domain', 'Private', 'Public') {
        [pscustomobject]@{ Name = $profile; Enabled = 'True'; AllowLocalFirewallRules = 'True' }
    }
}
function Set-NetFirewallProfile { throw 'Unexpected profile change during simulation' }
function Get-NetFirewallRule {
    param($PolicyStore, $Name)
    if ($PolicyStore -ne 'ActiveStore') { throw 'Expected active policy lookup' }
    $rulesByName[$Name]
}
function Get-NetFirewallApplicationFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process {
        $program = if ($caseName -eq 'wrong-filter') { $decoyPython } else { $Rule.Program }
        [pscustomobject]@{ Program = $program }
    }
}
function Remove-NetFirewallRule {
    param($Name)
    $null = $rulesByName.Remove($Name)
}

$python = Resolve-CiExecutable $PythonPath 'python.exe'
$scratch = (Get-Item -LiteralPath $ScratchRoot).FullName
$root = Join-Path $scratch "firewall-test-$([guid]::NewGuid())"
$initialPath = $env:PATH
try {
    $decoy = Join-Path $root 'decoy'
    $other = Join-Path $root 'other'
    $null = New-Item -ItemType Directory -Path $decoy, $other
    $decoyPython = Join-Path $decoy 'python.exe'
    [IO.File]::WriteAllText($decoyPython, '')
    [IO.File]::WriteAllText((Join-Path $other 'python.exe'), '')
    $env:PATH = "$decoy;$other;$initialPath"
    if (@(Get-Command python.exe -CommandType Application).Count -lt 2) {
        throw 'Multiple-interpreter fixture did not produce multiple matches'
    }

    $probe = Join-Path $root 'probe.py'
    [IO.File]::WriteAllText($probe, "from pathlib import Path`nPath(__file__).with_suffix('.ran').touch()`n")
    $marker = Join-Path $root 'probe.ran'
    $cases = [ordered]@{
        'missing'       = 'ffprobe\.exe'
        'wrong-type'    = 'Expected a regular ffprobe\.exe'
        'relative-path' = 'Expected an absolute path for python\.exe'
        'inactive'     = 'Expected an active outbound block'
        'wrong-filter' = 'Expected an active outbound block'
        'multiple'     = ''
    }
    foreach ($caseName in $cases.Keys) {
        $rulesByName = @{}
        $media = Join-Path $root $caseName
        $null = New-Item -ItemType Directory -Path $media
        [IO.File]::WriteAllText((Join-Path $media 'ffmpeg.exe'), '')
        $ffprobe = Join-Path $media 'ffprobe.exe'
        if ($caseName -eq 'wrong-type') {
            $null = New-Item -ItemType Directory -Path $ffprobe
        } elseif ($caseName -ne 'missing') {
            [IO.File]::WriteAllText($ffprobe, '')
        }

        $candidate = if ($caseName -eq 'relative-path') { 'python.exe' } else { $python }
        $failure = ''
        try {
            Invoke-CiWindowsTests -PythonPath $candidate -MediaDirectory $media -TestScript $probe
        } catch {
            $failure = $_.Exception.Message
        }
        $ran = Test-Path -LiteralPath $marker
        $expected = $cases[$caseName]
        if ($rulesByName.Count -ne 0 -or $ran -ne ($caseName -eq 'multiple') -or
            (!$expected -and $failure) -or ($expected -and $failure -notmatch $expected)) {
            throw "Unexpected result for $caseName ($failure)"
        }
        Write-Output "PASS $caseName"
    }
} finally {
    $env:PATH = $initialPath
    if (Test-Path -LiteralPath $root) {
        $resolved = (Resolve-Path -LiteralPath $root).ProviderPath
        if ($resolved -ne $root -or !$resolved.StartsWith((Join-Path $scratch 'firewall-test-'))) {
            throw 'Unexpected regression fixture directory'
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
