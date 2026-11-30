param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[0-9]+(\.[0-9]+){3}$')]
    [string]$Address
)

$ErrorActionPreference = 'Stop'
$path = Join-Path $env:WINDIR 'System32\drivers\etc\hosts'
$names = @('metrics-llama.local', 'metrics-jaeger.local', 'metrics-grafana.local')
$current = @{}
$conflict = $false
$lines = Get-Content -LiteralPath $path -Encoding UTF8
$kept = foreach ($line in $lines) {
    $parts = $line -split '#', 2
    $fields = $parts[0].Trim() -split '\s+'
    if ($fields.Count -lt 2) { $line; continue }

    $aliases = $fields[1..($fields.Count - 1)]
    $remaining = @($aliases | Where-Object { $_ -notin $names })
    if ($remaining.Count -eq $aliases.Count) { $line; continue }

    foreach ($name in $aliases | Where-Object { $_ -in $names }) {
        if ($fields[0] -eq $Address) { $current[$name] = $true } else { $conflict = $true }
    }
    $comment = if ($parts.Count -eq 2) { '#' + $parts[1] } else { '' }
    if ($remaining.Count -gt 0) {
        "$($fields[0]) $($remaining -join ' ') $comment".TrimEnd()
    } elseif ($comment) {
        $comment
    }
}
if (!$conflict -and $current.Count -eq $names.Count) { exit 0 }

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = ([Security.Principal.WindowsPrincipal]$identity).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (!$admin) {
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Address $Address"
    $process = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $arguments
    exit $process.ExitCode
}

$entries = foreach ($name in $names) { "$Address $name" }
[IO.File]::WriteAllLines($path, [string[]](@($kept) + $entries), [Text.UTF8Encoding]::new($false))
