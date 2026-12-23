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
        Profile = $Profile; Enabled = if ($caseName -in 'inactive', 'primary-and-cleanup') { 'False' } else { 'True' }
    }
}
function Get-NetFirewallProfile {
    param($PolicyStore)
    foreach ($profile in 'Domain', 'Private', 'Public') {
        [pscustomobject]@{ Name = $profile; Enabled = $profileStates[$profile]; AllowLocalFirewallRules = 'True' }
    }
}
function Set-NetFirewallProfile {
    param($PolicyStore, $Profile, $Enabled)
    if ($PolicyStore -ne 'PersistentStore') { throw 'Expected persistent profile change' }
    $profileAttempts.Add("${Profile}:$Enabled")
    if ($caseName -eq 'enable-failure' -and $Profile -eq 'Public' -and $Enabled -eq 'True') {
        throw 'Simulated profile enable failure'
    }
    if ($caseName -eq 'primary-and-cleanup' -and $Profile -eq 'Private' -and $Enabled -eq 'False') {
        throw 'Simulated profile restore failure'
    }
    $profileStates[$Profile] = $Enabled
}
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
    $removalAttempts.Add($Name)
    if ($caseName -in 'cleanup-only', 'primary-and-cleanup' -and $Name -like '* python.exe') {
        throw 'Simulated rule removal failure'
    }
    $null = $rulesByName.Remove($Name)
}
function Assert-CiNativeProgram {
    param($Program, $Arguments, $ExpectedOutput)
    if ($Program -notin @($rulesByName.Values | ForEach-Object Program)) {
        throw 'Executable probe did not use a firewall rule path'
    }
    $nativeProbes.Add([IO.Path]::GetFileName($Program))
    if ($caseName -eq 'broken-executable') { throw 'Simulated executable probe failure' }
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
        'restore-profiles' = ''
        'enable-failure' = 'Simulated profile enable failure'
        'primary-and-cleanup' = 'Expected an active outbound block'
        'cleanup-only' = '^Firewall cleanup failed in 1 operation'
        'broken-executable' = 'Simulated executable probe failure'
    }
    foreach ($caseName in $cases.Keys) {
        if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker }
        $rulesByName = @{ 'unrelated-rule' = [pscustomobject]@{ Program = 'unrelated' } }
        $profileStates = @{ Domain = 'True'; Private = 'True'; Public = 'True' }
        if ($caseName -in 'restore-profiles', 'enable-failure', 'primary-and-cleanup') {
            $profileStates.Private = $profileStates.Public = 'False'
        }
        $profileAttempts = [Collections.Generic.List[string]]::new()
        $removalAttempts = [Collections.Generic.List[string]]::new()
        $nativeProbes = [Collections.Generic.List[string]]::new()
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
        $auditWarnings = @()
        try {
            Invoke-CiWindowsTests -PythonPath $candidate -MediaDirectory $media -TestScript $probe -WarningVariable auditWarnings
        } catch {
            $failure = $_.Exception.Message
        }
        $ran = Test-Path -LiteralPath $marker
        $expected = $cases[$caseName]
        $expectedRun = $caseName -in 'multiple', 'restore-profiles', 'cleanup-only'
        $expectedRules = if ($caseName -in 'cleanup-only', 'primary-and-cleanup') { 2 } else { 1 }
        $expectedRemovals = if ($caseName -in 'missing', 'wrong-type', 'relative-path') { 0 } else { 4 }
        if (!$rulesByName.ContainsKey('unrelated-rule') -or $rulesByName.Count -ne $expectedRules -or
            $removalAttempts.Count -ne $expectedRemovals -or $ran -ne $expectedRun -or
            (!$expected -and $failure) -or ($expected -and $failure -notmatch $expected)) {
            throw "Unexpected result for $caseName ($failure)"
        }
        if ($expectedRun -and ($nativeProbes -join ',') -ne 'ffmpeg.exe,ffprobe.exe,cmd.exe') {
            throw "Unexpected executable probes for $caseName"
        }
        $expectedProfileChanges = switch ($caseName) {
            'restore-profiles' { 'Private:True,Public:True,Private:False,Public:False' }
            'primary-and-cleanup' { 'Private:True,Public:True,Private:False,Public:False' }
            'enable-failure' { 'Private:True,Public:True,Private:False' }
            default { '' }
        }
        if (($profileAttempts -join ',') -ne $expectedProfileChanges -or
            ($expectedProfileChanges -and $profileStates.Public -ne 'False') -or
            ($caseName -in 'restore-profiles', 'enable-failure' -and $profileStates.Private -ne 'False')) {
            throw "Unexpected profile changes for $caseName"
        }
        if ($caseName -eq 'primary-and-cleanup' -and
            ("$auditWarnings" -notmatch 'Simulated rule removal failure' -or
             "$auditWarnings" -notmatch 'Simulated profile restore failure')) {
            throw 'Both cleanup failures must be reported with the primary error'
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
