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
        foreach ($profile in Get-NetFirewallProfile | Where-Object Enabled -eq 'False') {
            Set-NetFirewallProfile -Profile $profile.Name -Enabled True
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
        Write-Output 'Verified effective outbound firewall rules for the test executables'
        & $python $TestScript
        if ($LASTEXITCODE -ne 0) { throw "Python tests failed with exit code $LASTEXITCODE" }
    } finally {
        $env:PATH = $previousPath
        $env:ComSpec = $previousComSpec
        $env:NoDefaultCurrentDirectoryInExePath = $previousSearchPolicy
        foreach ($rule in $rules) {
            Remove-NetFirewallRule -Name $rule.Name
        }
    }
}
