param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9._-]+\.exe$')]
    [string]$ExecutableName,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$DeviceId,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 86400)]
    [int]$TimeoutSeconds,

    [switch]$V1
)

$ErrorActionPreference = 'Stop'
$sourceIdentifier = 'EndpointPolicyMonitor.ProcessStart.' + [guid]::NewGuid().ToString('N')
$subscribed = $false

try {
    if ($V1) {
        $deviceUuid = [guid]::ParseExact($DeviceId, 'D')
        [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    }
    # The validated name contains no WQL string delimiters.
    $query = "SELECT * FROM Win32_ProcessStartTrace WHERE ProcessName = '$ExecutableName'"
    Register-WmiEvent -Query $query -SourceIdentifier $sourceIdentifier | Out-Null
    $subscribed = $true

    [Console]::Error.WriteLine("Ready: launch a fresh $ExecutableName process on this PC (waiting up to $TimeoutSeconds seconds).")
    $eventRecord = Wait-Event -SourceIdentifier $sourceIdentifier -Timeout $TimeoutSeconds
    if ($null -eq $eventRecord) {
        [Console]::Error.WriteLine("Timed out: no $ExecutableName launch was observed within $TimeoutSeconds seconds.")
        exit 2
    }

    $processEvent = $eventRecord.SourceEventArgs.NewEvent
    $userId = $null
    $actor = $null
    if ($null -ne $processEvent.Sid -and $processEvent.Sid.Length -gt 0) {
        try {
            $sid = [System.Security.Principal.SecurityIdentifier]::new([byte[]]$processEvent.Sid, 0)
            $actor = [ordered]@{ sid = $sid.Value }
            try {
                $userId = $sid.Translate([System.Security.Principal.NTAccount]).Value
                $actor.username = $userId
            }
            catch [System.Security.Principal.IdentityNotMappedException] {
                $userId = $sid.Value
            }
        }
        catch {
            [Console]::Error.WriteLine("Account limitation: the event SID could not be decoded; user_id is null. $($_.Exception.Message)")
        }
    }
    else {
        [Console]::Error.WriteLine('Account limitation: this process-start event did not include a SID; user_id is null.')
    }

    $occurredAt = [DateTime]::FromFileTimeUtc([long]$processEvent.TIME_CREATED).ToString('yyyy-MM-ddTHH:mm:ss.fffffffZ', [Globalization.CultureInfo]::InvariantCulture)
    if ($V1) {
        if ($processEvent.ProcessID -lt 1) { throw 'Missing process ID.' }
        [pscustomobject][ordered]@{
            event_id       = [guid]::NewGuid().ToString()
            schema_version = 1
            event_type     = 'application_launch'
            source         = 'windows_collector'
            device_id      = $deviceUuid.ToString()
            occurred_at    = $occurredAt
            actor          = $actor
            payload        = [ordered]@{
                application_id = [string]$processEvent.ProcessName
                process_id     = [uint32]$processEvent.ProcessID
            }
        } | ConvertTo-Json -Depth 4 -Compress
        return
    }
    [pscustomobject][ordered]@{
        event_type     = 'application_launch'
        application_id = [string]$processEvent.ProcessName
        device_id      = $DeviceId
        user_id        = $userId
        occurred_at    = $occurredAt
    } | ConvertTo-Json -Compress
}
catch {
    [Console]::Error.WriteLine("Capture failed: $($_.Exception.Message)")
    exit 1
}
finally {
    if ($subscribed) {
        Unregister-Event -SourceIdentifier $sourceIdentifier -ErrorAction SilentlyContinue
        Remove-Event -SourceIdentifier $sourceIdentifier -ErrorAction SilentlyContinue
    }
}
