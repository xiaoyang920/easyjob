function Resolve-EasyJobJavaHome([string]$Requested) {
    if ($Requested) { return $Requested }
    $workspaceDrive = [IO.Path]::GetPathRoot($PSScriptRoot)
    $fromPath = Get-Command java.exe -ErrorAction SilentlyContinue
    $javaOnPath = if ($fromPath) { Split-Path -Parent (Split-Path -Parent $fromPath.Source) }
    $candidates = @($env:EASYJOB_JAVA_HOME, $env:JAVA_HOME, (Join-Path $workspaceDrive 'jdk'), $javaOnPath)
    foreach ($candidate in $candidates) {
        if (!$candidate) { continue }
        $release = Join-Path $candidate 'release'
        if ((Test-Path -LiteralPath $release -PathType Leaf) -and
            (Select-String -LiteralPath $release -Pattern '^JAVA_VERSION="21(?:\.|")' -Quiet)) {
            return $candidate
        }
    }
    throw 'JDK 21 not found. Set EASYJOB_JAVA_HOME or pass -JavaHome.'
}

function Resolve-EasyJobExecutable([string]$Requested, [string]$Command) {
    if ($Requested) { return $Requested }
    $tool = Get-Command $Command -ErrorAction SilentlyContinue
    if ($tool) { return $tool.Source }
    throw "Executable $Command not found on PATH."
}

function Resolve-EasyJobApplicationHome([string]$Requested, [string]$Directory, [string]$RelativeExecutable) {
    if ($Requested) { return $Requested }
    $workspaceDrive = [IO.Path]::GetPathRoot($PSScriptRoot)
    $base = Join-Path (Join-Path $workspaceDrive 'applications') $Directory
    if (Test-Path -LiteralPath $base -PathType Container) {
        $candidates = @(Get-Item -LiteralPath $base) +
            @(Get-ChildItem -LiteralPath $base -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue)
        # Directory enumeration can return a legacy Elasticsearch installation before the project's version.
        if ($Directory -eq 'ES') {
            foreach ($candidate in $candidates) {
                if ((Test-Path -LiteralPath (Join-Path $candidate.FullName 'lib/elasticsearch-9.2.4.jar') -PathType Leaf) -and
                    (Test-Path -LiteralPath (Join-Path $candidate.FullName $RelativeExecutable) -PathType Leaf)) {
                    return $candidate.FullName
                }
            }
        }
        foreach ($candidate in $candidates) {
            if (Test-Path -LiteralPath (Join-Path $candidate.FullName $RelativeExecutable) -PathType Leaf) {
                return $candidate.FullName
            }
        }
    }
    throw "Set the installation directory for $RelativeExecutable via the launcher parameter or its environment variable."
}
