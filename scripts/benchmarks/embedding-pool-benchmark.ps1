[CmdletBinding()]
param(
    [string]$JavaHome = $env:EASYJOB_JAVA_HOME,
    [string]$Maven = $env:EASYJOB_MAVEN,
    [string]$MavenRepository = $env:EASYJOB_MAVEN_REPOSITORY,
    [switch]$Capacity100Only
)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$previousJava = $env:JAVA_HOME
$previousBenchmark = $env:EASYJOB_EMBEDDING_BENCHMARK
. (Join-Path $taskRoot 'scripts/local-toolchain.ps1')
$JavaHome = Resolve-EasyJobJavaHome $JavaHome
$Maven = Resolve-EasyJobExecutable $Maven 'mvn.cmd'
Push-Location $taskRoot
try {
    $env:JAVA_HOME = $JavaHome
    $env:EASYJOB_EMBEDDING_BENCHMARK = '1'
    $benchmarkTest = if ($Capacity100Only) { 'EmbeddingPoolBenchmarkTests#compareConsumersAndWorkersAtCapacity100' } else { 'EmbeddingPoolBenchmarkTests' }
    $mavenArguments = @('-pl','services/search-index-service','-am','-Dsurefire.failIfNoSpecifiedTests=false')
    if ($MavenRepository) { $mavenArguments += "-Dmaven.repo.local=$MavenRepository" }
    & $Maven @mavenArguments "-Dtest=$benchmarkTest" test
    if ($LASTEXITCODE -ne 0) { throw "Embedding benchmark failed (exit $LASTEXITCODE)" }
    Write-Output 'Reports: logs/embedding-pool-benchmark.json, logs/embedding-consumer-benchmark.json, logs/embedding-window-benchmark.json, logs/embedding-capacity100-benchmark.json; synthetic loopback API, zero paid model calls.'
} finally {
    $env:JAVA_HOME = $previousJava
    $env:EASYJOB_EMBEDDING_BENCHMARK = $previousBenchmark
    Pop-Location
}
