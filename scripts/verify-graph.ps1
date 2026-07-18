param(
    [string]$BaseUrl = "http://127.0.0.1:3333"
)

$ErrorActionPreference = "Stop"

function Require-Ok($Condition, [string]$Message) {
    if (-not $Condition) {
        throw $Message
    }
}

try {
    $openapi = Invoke-RestMethod -Uri "$BaseUrl/openapi.json" -Method Get
    Require-Ok ($openapi.info.title -eq "Local Code Graph") "Unexpected API title: $($openapi.info.title)"

    $paths = @($openapi.paths.PSObject.Properties.Name)
    Require-Ok ($paths -contains "/graph") "Missing /graph route"
    Require-Ok ($paths -contains "/query/nl") "Missing /query/nl route"
    Require-Ok ($paths -contains "/edges") "Missing /edges route"

    $graph = Invoke-RestMethod -Uri "$BaseUrl/graph" -Method Get
    Require-Ok ($graph.nodes.Count -gt 0) "Graph returned no nodes"
    Require-Ok ($graph.edges.Count -gt 0) "Graph returned no edges"

    $nl = Invoke-RestMethod -Uri "$BaseUrl/query/nl" -Method Post -ContentType "application/json" -Body '{"q":"server"}'
    Require-Ok ($nl.results.Count -gt 0) "NL query returned no results"

    Write-Host "PASS: API and graph checks succeeded"
    Write-Host "nodes=$($graph.nodes.Count) edges=$($graph.edges.Count) nl_results=$($nl.results.Count)"
    exit 0
}
catch {
    Write-Host "FAIL: $($_.Exception.Message)"
    exit 1
}
