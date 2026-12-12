param(
    [Parameter(Mandatory = $true)][string]$Evidence,
    [Parameter(Mandatory = $true)][string]$Output
)
$ErrorActionPreference = "Stop"
$raw = Get-Content -LiteralPath $Evidence -Raw -Encoding UTF8
# Windows PowerShell may unwrap a single-element array during conversion.
if ($raw -notmatch '^\s*\{') {
    throw "SelfWorkFlow: invalid-scenario-evidence"
}
$value = ConvertFrom-Json -InputObject $raw
$record = [ordered]@{
    schemaVersion = 1
    runId = $value.runId
    mode = $value.mode
    model = $value.model
    reasoningEffort = $value.reasoningEffort
    scenarioHash = $value.scenarioHash
    skillHash = $value.skillHash
    inputRunHash = $value.inputRunHash
    resultHash = $value.resultHash
}
if ($value.PSObject.Properties['scenarioId'] -or $value.PSObject.Properties['workerScenarioHash']) {
    # Count Unicode code points like Python, including IDs with surrogate pairs.
    if ($value.scenarioId -isnot [string] -or
        $value.workerScenarioHash -isnot [string] -or
        [string]::IsNullOrWhiteSpace($value.scenarioId) -or
        [System.Text.Encoding]::UTF32.GetByteCount($value.scenarioId) -gt (128 * 4) -or
        $value.workerScenarioHash -cnotmatch '\Asha256:[0-9a-f]{64}\z') {
        throw "SelfWorkFlow: invalid-scenario-evidence"
    }
    $record["scenarioId"] = $value.scenarioId
    $record["workerScenarioHash"] = $value.workerScenarioHash
}
$json = $record | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText([System.IO.Path]::GetFullPath($Output), $json + "`n", [System.Text.UTF8Encoding]::new($false))
