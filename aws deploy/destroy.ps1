[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [string]$BackupDirectory = (Join-Path $PSScriptRoot '..\data\aws-backups'),
    [switch]$UseExistingBackup
)

$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)

    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program exited with code $LASTEXITCODE."
    }
}

$terraformDirectory = "-chdir=$PSScriptRoot"
$scratch = Join-Path ([IO.Path]::GetTempPath()) "still-destroy-$([guid]::NewGuid().ToString('N'))"
$planFile = Join-Path $scratch 'destroy.tfplan'
$requestFile = Join-Path $scratch 'request.json'
$utf8 = [Text.UTF8Encoding]::new($false)
[void][IO.Directory]::CreateDirectory($scratch)

try {
    Invoke-Checked terraform @($terraformDirectory, 'plan', '-destroy', '-input=false', "-out=$planFile")
    $plan = Invoke-Checked terraform @($terraformDirectory, 'show', '-json', $planFile) | ConvertFrom-Json
    $deletions = @($plan.resource_changes | Where-Object { $_.mode -eq 'managed' -and $_.change.actions -contains 'delete' })
    if ($deletions.Count -eq 0) {
        Write-Host 'No AWS resources remain in this Terraform stack.'
        return
    }

    $instance = ($deletions | Where-Object address -eq 'aws_instance.host').change.before
    $bucket = ($deletions | Where-Object address -eq 'aws_s3_bucket.store').change.before
    $repository = ($deletions | Where-Object address -eq 'aws_ecr_repository.app').change.before
    if (-not $PSCmdlet.ShouldProcess('the Still Journal Terraform stack shown above', 'Save the journal locally and permanently remove AWS resources and stored versions')) {
        return
    }

    if ($instance -and $instance.instance_state -ne 'running' -and -not $UseExistingBackup) {
        throw 'EC2 is not running. Start it to capture a final journal backup, or rerun with -UseExistingBackup to keep the last S3 copy.'
    }

    if ($instance.instance_state -eq 'running' -and $bucket) {
        Write-Host 'Stopping journal writes and creating the final backup on EC2.'
        $commands = @{
            commands = @(
                'set -eu'
                'if [ -f /etc/systemd/system/still-backup.timer ]; then systemctl stop still-backup.timer; fi'
                'if [ -f /opt/still/current/compose.yaml ]; then cd /opt/still/current && docker compose stop journal; fi'
                'if [ -f /opt/still/data/journal.sqlite3 ]; then /opt/still/backup.sh; fi'
            )
        }
        [IO.File]::WriteAllText($requestFile, ($commands | ConvertTo-Json -Compress), $utf8)
        $command = Invoke-Checked aws @('ssm', 'send-command', '--region', $instance.region, '--instance-ids', $instance.id,
            '--document-name', 'AWS-RunShellScript', '--parameters', "file://$requestFile",
            '--query', 'Command.CommandId', '--output', 'text', '--no-cli-pager')
        try {
            Invoke-Checked aws @('ssm', 'wait', 'command-executed', '--region', $instance.region,
                '--command-id', $command, '--instance-id', $instance.id, '--no-cli-pager')
        } catch {
            Invoke-Checked aws @('ssm', 'get-command-invocation', '--region', $instance.region,
                '--command-id', $command, '--instance-id', $instance.id,
                '--query', '{Status:Status,Error:StandardErrorContent}', '--output', 'json', '--no-cli-pager')
            throw 'The final EC2 backup failed. AWS storage has been left intact.'
        }
    }

    if ($bucket) {
        $stored = Invoke-Checked aws @('s3api', 'list-object-versions', '--region', $bucket.region,
            '--bucket', $bucket.bucket, '--output', 'json', '--no-cli-pager') | ConvertFrom-Json
        $snapshot = $stored.Versions | Where-Object Key -ceq 'recovery/journal.sqlite3' |
            Sort-Object { [DateTimeOffset]$_.LastModified } -Descending | Select-Object -First 1
        if ($snapshot) {
            $destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDirectory)
            [void][IO.Directory]::CreateDirectory($destination)
            $backup = Join-Path $destination "journal-aws-$(Get-Date -Format 'yyyyMMdd-HHmmssfff').sqlite3"
            $download = "$backup.part"
            try {
                $metadata = Invoke-Checked aws @('s3api', 'get-object', '--region', $bucket.region, '--bucket', $bucket.bucket,
                    '--key', $snapshot.Key, '--version-id', $snapshot.VersionId, '--checksum-mode', 'ENABLED',
                    '--output', 'json', '--no-cli-pager', $download) | ConvertFrom-Json
                if ($metadata.ContentLength -le 0 -or (Get-Item -LiteralPath $download).Length -ne $metadata.ContentLength) {
                    throw 'The downloaded journal backup is incomplete.'
                }
                [IO.File]::Move($download, $backup)
                Write-Host "Journal backup saved to $backup"
            } finally {
                [IO.File]::Delete($download)
            }
        } else {
            Write-Host 'No journal snapshot was found in S3.'
        }

        Write-Host "Emptying all object versions from $($bucket.bucket)."
        $objects = @(@($stored.Versions) + @($stored.DeleteMarkers) | Where-Object { $_ -and $_.Key })
        for ($offset = 0; $offset -lt $objects.Count; $offset += 1000) {
            $end = [Math]::Min($offset + 999, $objects.Count - 1)
            $batch = @{ Quiet = $true; Objects = @($objects[$offset..$end] | Select-Object Key, VersionId) }
            [IO.File]::WriteAllText($requestFile, ($batch | ConvertTo-Json -Depth 4 -Compress), $utf8)
            $deleted = Invoke-Checked aws @('s3api', 'delete-objects', '--region', $bucket.region,
                '--bucket', $bucket.bucket, '--delete', "file://$requestFile", '--output', 'json', '--no-cli-pager') | ConvertFrom-Json
            if ($deleted.Errors) {
                throw "S3 refused to remove one or more versions. Retry after resolving: $($deleted.Errors[0].Code)"
            }
        }
    }

    if ($repository) {
        Write-Host "Deleting the ECR repository $($repository.name) and its images."
        Invoke-Checked aws @('ecr', 'delete-repository', '--region', $repository.region,
            '--repository-name', $repository.name, '--force', '--no-cli-pager') | Out-Null
    }

    Invoke-Checked terraform @($terraformDirectory, 'destroy', '-input=false', '-auto-approve')
} finally {
    [IO.File]::Delete($requestFile)
    [IO.File]::Delete($planFile)
    [IO.Directory]::Delete($scratch)
}
