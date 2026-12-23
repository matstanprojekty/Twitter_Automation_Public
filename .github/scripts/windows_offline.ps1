function Resolve-CiExecutable {
    param([string]$Path, [string]$ExpectedName)

    if (!$Path -or ![IO.Path]::IsPathFullyQualified($Path)) {
        throw "Expected an absolute path for $ExpectedName"
    }
    $item = Get-Item -LiteralPath $Path -ErrorAction Stop
    if ($item -isnot [IO.FileInfo] -or $item.Name -ne $ExpectedName -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular $ExpectedName executable at $Path"
    }
    return $item.FullName
}

function Invoke-CiWindowsTests {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$PythonPath,
        [Parameter(Mandatory)][string]$MediaDirectory,
        [Parameter(Mandatory)][string]$TestScript
    )

    $ErrorActionPreference = 'Stop'
    $systemDirectory = [Environment]::SystemDirectory
    $programs = [ordered]@{
        'python.exe' = Resolve-CiExecutable $PythonPath 'python.exe'
        'ffmpeg.exe' = Resolve-CiExecutable (Join-Path $MediaDirectory 'ffmpeg.exe') 'ffmpeg.exe'
        'ffprobe.exe' = Resolve-CiExecutable (Join-Path $MediaDirectory 'ffprobe.exe') 'ffprobe.exe'
        'cmd.exe' = Resolve-CiExecutable (Join-Path $systemDirectory 'cmd.exe') 'cmd.exe'
    }
    $group = "Offline CI $([guid]::NewGuid())"
    $rules = @()
    $changedProfiles = @()
    $primaryError = $null
    $cleanupErrors = [Collections.Generic.List[string]]::new()
    $previousPath = $env:PATH
    $previousComSpec = $env:ComSpec
    $previousSearchPolicy = $env:NoDefaultCurrentDirectoryInExePath
    try {
        foreach ($name in $programs.Keys) {
            $ruleName = "$group $name"
            $null = New-NetFirewallRule -Name $ruleName -DisplayName $ruleName -Group $group `
                -Program $programs[$name] -Direction Outbound -Action Block -Profile Any
            $rules += @{ Name = $ruleName; Program = $programs[$name] }
        }
        foreach ($profile in Get-NetFirewallProfile -PolicyStore PersistentStore | Where-Object Enabled -eq 'False') {
            $original = @{ Name = $profile.Name; Enabled = $profile.Enabled }
            Set-NetFirewallProfile -PolicyStore PersistentStore -Profile $original.Name -Enabled True
            $changedProfiles += $original
        }
        $profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
        if ($profiles.Count -ne 3 -or ($profiles | Where-Object {
            $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False'
        })) {
            throw 'Active firewall policy does not enable local rules on all profiles'
        }
        foreach ($rule in $rules) {
            $active = @(Get-NetFirewallRule -PolicyStore ActiveStore -Name $rule.Name)
            if ($active.Count -ne 1 -or $active[0].Enabled -ne 'True' -or
                $active[0].Direction -ne 'Outbound' -or $active[0].Action -ne 'Block' -or
                $active[0].Profile -ne 'Any') {
                throw "Expected an active outbound block for $($rule.Program)"
            }
            $filters = @($active[0] | Get-NetFirewallApplicationFilter)
            if ($filters.Count -ne 1 -or $filters[0].Program -ne $rule.Program) {
                throw "Expected an active outbound block for $($rule.Program)"
            }
        }

        # Match the actual lookups used by the engines and test fixtures.
        $env:PATH = "$(Split-Path -LiteralPath $programs['ffmpeg.exe']);$systemDirectory"
        $env:ComSpec = $programs['cmd.exe']
        $env:NoDefaultCurrentDirectoryInExePath = '1'
        $python = $programs['python.exe']
        $resolved = & $python -I -S -c 'import json, shutil, sys; print(json.dumps([sys.executable, shutil.which("ffmpeg"), shutil.which("ffprobe")]))'
        if ($LASTEXITCODE -ne 0) { throw 'Could not verify the test interpreter and tool paths' }
        $actualPaths = ConvertFrom-Json -InputObject $resolved -NoEnumerate
        $names = @('python.exe', 'ffmpeg.exe', 'ffprobe.exe')
        if ($actualPaths.Count -ne $names.Count) { throw 'Unexpected executable lookup result' }
        for ($i = 0; $i -lt $names.Count; $i++) {
            $actual = Resolve-CiExecutable $actualPaths[$i] $names[$i]
            if ($actual -ne $programs[$names[$i]]) {
                throw "Resolved $($names[$i]) differs from its firewall rule"
            }
        }
        Assert-CiNativeProgram $programs['ffmpeg.exe'] @('-version') '^ffmpeg version '
        Assert-CiNativeProgram $programs['ffprobe.exe'] @('-version') '^ffprobe version '
        Assert-CiNativeProgram $programs['cmd.exe'] @('/d', '/c', 'ver') '.'
        Write-Output 'Verified effective outbound firewall rules for the test executables'
        & $python $TestScript
        if ($LASTEXITCODE -ne 0) { throw "Python tests failed with exit code $LASTEXITCODE" }
    } catch {
        $primaryError = $_
    } finally {
        $env:PATH = $previousPath
        $env:ComSpec = $previousComSpec
        $env:NoDefaultCurrentDirectoryInExePath = $previousSearchPolicy
        foreach ($rule in $rules) {
            try {
                Remove-NetFirewallRule -Name $rule.Name
            } catch {
                $cleanupErrors.Add("Remove rule $($rule.Name): $($_.Exception.Message)")
            }
        }
        foreach ($profile in $changedProfiles) {
            try {
                Set-NetFirewallProfile -PolicyStore PersistentStore -Profile $profile.Name -Enabled $profile.Enabled
            } catch {
                $cleanupErrors.Add("Restore profile $($profile.Name): $($_.Exception.Message)")
            }
        }
    }
    foreach ($failure in $cleanupErrors) {
        Write-Warning "Firewall cleanup failed: $failure" -WarningAction Continue
    }
    if ($null -ne $primaryError) { $PSCmdlet.ThrowTerminatingError($primaryError) }
    if ($cleanupErrors.Count) { throw "Firewall cleanup failed in $($cleanupErrors.Count) operation(s)" }
}

function Assert-CiNativeProgram {
    param([string]$Program, [string[]]$Arguments, [string]$ExpectedOutput)

    $output = @(& $Program @Arguments)
    if ($LASTEXITCODE -ne 0 -or !($output -match $ExpectedOutput)) {
        throw "Expected a working $([IO.Path]::GetFileName($Program)) at its firewall rule path"
    }
}
