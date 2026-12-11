<#
Weekly off-server backup of Y-finder's harvested catalog metadata (docs/operations.md).

Packs /var/lib/yfinder/harvest (plus the small shares and feedback folders) on the server (scripts/backup_pack.sh,
low priority), checks it, copies it to this PC,
uploads it as a release of the private repository gladcolor/yfinder-data, keeps the newest four releases, records
the upload on the server (scripts/health.py warns when the last one is old) and removes the temporary copies.

Run by the Windows task "Y-finder harvest backup" (Sundays 12:00; it runs later if the PC was off, and retries).
Needs deploy/host.txt (user@host), ssh access to the server and gh signed in to GitHub. No password or token is
stored by this script. Log: %LOCALAPPDATA%\yfinder-backup\backup.log
#>
param([string]$Repo = 'gladcolor/yfinder-data', [int]$Keep = 4)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$server = (Get-Content (Join-Path $root 'deploy\host.txt') -Raw).Trim()
$day = Get-Date -Format 'yyyy-MM-dd'
$tag = "harvest-$day"
$work = Join-Path $env:LOCALAPPDATA 'yfinder-backup'
New-Item -ItemType Directory -Force $work | Out-Null
$local = Join-Path $work "yfinder-harvest-$day.tar.gz"
$log = Join-Path $work 'backup.log'
$pack = '/opt/yfinder/scripts/backup_pack.sh'

function Write-Log([string]$Message) {
    $line = "$(Get-Date -Format s) $Message"
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

function Test-Native([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)" }
}

$code = 0
try {
    Write-Log "start $tag"
    $null = & gh release view $tag --repo $Repo --json tagName
    if ($LASTEXITCODE -eq 0) { Write-Log "already backed up today ($tag)"; exit 0 }

    $info = @(& ssh -o BatchMode=yes $server "bash $pack pack $day")
    Test-Native 'packing on the server'
    if ($info.Count -lt 4) { throw "unexpected answer from the server: $($info -join ' / ')" }
    $remote, $sha, $size, $cards = $info[0].Trim(), $info[1].Trim().ToLower(), [int64]$info[2].Trim(), $info[3].Trim()
    Write-Log ("packed {0:N0} MB, {1} cards" -f ($size / 1MB), $cards)

    & scp -q -o BatchMode=yes "${server}:$remote" $local
    Test-Native 'copying the archive'
    $got = (Get-FileHash $local -Algorithm SHA256).Hash.ToLower()
    if ($got -ne $sha -or (Get-Item $local).Length -ne $size) { throw "the copy does not match the server's archive" }

    $notes = "Y-finder harvest folder (metadata only) plus shared links and votes on $day. Cards in the last nightly update: $cards. SHA-256: $sha. Restore: see docs/operations.md in gladcolor/Y-finder."
    & gh release create $tag $local --repo $Repo --title "Harvest $day" --notes $notes
    Test-Native 'uploading the release'
    Write-Log "uploaded $tag"

    & ssh -o BatchMode=yes $server "bash $pack done $day $tag"
    Test-Native 'recording the backup on the server'

    $tags = @(& gh release list --repo $Repo --limit 100 --json tagName --jq '.[].tagName') | Where-Object { $_ -like 'harvest-*' } | Sort-Object -Descending
    Test-Native 'listing releases'
    foreach ($old in ($tags | Select-Object -Skip $Keep)) {
        & gh release delete $old --repo $Repo --yes --cleanup-tag
        Test-Native "deleting $old"
        Write-Log "deleted old release $old"
    }
    Write-Log "done $tag"
}
catch {
    Write-Log "FAILED: $($_.Exception.Message)"
    $code = 1
}
finally {
    if (Test-Path $local) { Remove-Item $local -Force }
    # keep the log short
    $lines = @(Get-Content $log)
    if ($lines.Count -gt 500) { $lines | Select-Object -Last 500 | Set-Content -Path $log -Encoding UTF8 }
}
exit $code
