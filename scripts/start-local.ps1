param(
    [switch]$OpenBrowser,
    [switch]$Check,
    [switch]$KeepAlive,
    [switch]$Build,
    [switch]$SkipBuild,
    [switch]$Migrate,
    [switch]$Excel,
    [switch]$Tracing,
    [switch]$Reindex,
    [ValidateRange(30,900)][int]$TimeoutSeconds = 180,
    [string]$MySqlService = 'MySQL',
    [string]$JavaHome = $env:EASYJOB_JAVA_HOME,
    [string]$Maven = $env:EASYJOB_MAVEN,
    [string]$Node = $env:EASYJOB_NODE,
    [string]$ElasticsearchHome = $env:EASYJOB_ES_HOME,
    [string]$RabbitHome = $env:EASYJOB_RABBIT_HOME,
    [switch]$SkipExcel,
    [switch]$SkipMedia,
    [switch]$BlogVirtualThreads
)

$ErrorActionPreference = 'Stop'
if ($Excel -and $SkipExcel) { throw 'Use -Excel or -SkipExcel, not both.' }
# Keep explicit -Excel and -Excel:$false compatible with existing PowerShell callers.
$startExcel = !$SkipExcel -and (!$PSBoundParameters.ContainsKey('Excel') -or $Excel.IsPresent)
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-toolchain.ps1')
$JavaHome = Resolve-EasyJobJavaHome $JavaHome
if (!$SkipBuild) { $Maven = Resolve-EasyJobExecutable $Maven 'mvn.cmd' }
$Node = Resolve-EasyJobExecutable $Node 'node.exe'
$ElasticsearchHome = Resolve-EasyJobApplicationHome $ElasticsearchHome 'ES' 'bin/elasticsearch.bat'
$RabbitHome = Resolve-EasyJobApplicationHome $RabbitHome 'rabbitmq' 'sbin/rabbitmq-server.bat'
. (Join-Path $PSScriptRoot 'java-tracing.ps1')
[string[]]$authTracingArguments = @(Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-auth')
[string[]]$blogTracingArguments = @(Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-blog')
[string[]]$gatewayTracingArguments = @(Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-gateway')
[string[]]$indexTracingArguments = @(Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-search-index')
[string[]]$excelTracingArguments = if ($startExcel) { Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-excel' }
$logs = Join-Path $root 'logs'
$python = Join-Path $root 'services\python-agent\.venv\Scripts\python.exe'
$docker = 'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
$desktop = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
$image = 'redis/redis-stack@sha256:5d5154123426693540ea6c1d9e638eae2bf2024879c839db6fcfdd7717e817c7'
$blogRoot = Join-Path $root 'services/blog-service'
$jar = Join-Path $blogRoot 'target\easyjob-0.0.1-SNAPSHOT.jar'
$runtime = Join-Path $root 'temp\application-runtime.yml'
$gatewayJar = Join-Path $root 'services\gateway\target\easyjob-gateway-0.0.1-SNAPSHOT.jar'
$gatewayRuntime = Join-Path $root 'temp\gateway-runtime.yml'
$excelRoot = Join-Path $root 'services/excel-service'
$excelJar = Join-Path $excelRoot 'target\easyjob-excel-0.0.1-SNAPSHOT.jar'
$excelRuntime = Join-Path $root 'temp\excel-runtime.yml'
$mediaJar = Join-Path $root 'services\media-service\target\easyjob-media-0.0.1-SNAPSHOT.jar'
$indexRoot = Join-Path $root 'services/search-index-service'
$indexJar = Join-Path $indexRoot 'target\easyjob-search-index-0.0.1-SNAPSHOT.jar'
$indexContract = Join-Path $root 'search-index-common\src\main'

function Write-Step([string]$Message) { Write-Host ('[{0:HH:mm:ss}] {1}' -f (Get-Date), $Message) }

function Test-Port([int]$Port) {
    $client = [Net.Sockets.TcpClient]::new()
    try { return $client.ConnectAsync('127.0.0.1', $Port).Wait(300) -and $client.Connected }
    catch { return $false } finally { $client.Dispose() }
}

function Wait-Ready([string]$Name, [scriptblock]$Probe, $Process = $null, [switch]$SpringBoot) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $failure = "$Name not ready after $TimeoutSeconds seconds."
    $outputLog = Join-Path $logs "$Name.out.log"
    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        if (& $Probe) { Write-Step "$Name ready."; return }
        if ($null -ne $Process) {
            $Process.Refresh()
            if ($Process.HasExited) { throw "$Name exited (code $($Process.ExitCode)). Check $logs\$Name.err.log and $Name.out.log." }
            if ($SpringBoot -and (Select-String -LiteralPath $outputLog -Pattern ' - Application run failed\s*$' -Quiet -ErrorAction SilentlyContinue)) {
                $failure = "$Name reported a Spring Boot startup failure."
                break
            }
        }
        Start-Sleep -Seconds 1
    }
    if ($SpringBoot -and $null -ne $Process) {
        if (!$Process.HasExited) { Stop-Process -InputObject $Process -Force -ErrorAction SilentlyContinue }
        throw "$failure Check $outputLog and $logs\$Name.err.log."
    }
    throw "$failure Check logs/; resolve the failure and run again."
}

function Start-Hidden([string]$Name, [string]$File, [string]$ArgumentLine, [string]$Directory) {
    $process = Start-Process -FilePath $File -ArgumentList $ArgumentLine -WorkingDirectory $Directory `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs "$Name.out.log") `
        -RedirectStandardError (Join-Path $logs "$Name.err.log") -PassThru
    Write-Step "$Name started (PID $($process.Id))."
    return $process
}

function Invoke-Logged([string]$Name, [string]$File, [string[]]$Arguments, [string]$Directory) {
    # Native stderr is logged; its exit code decides success, including on Windows PowerShell 5.
    $ErrorActionPreference = 'Continue'
    Push-Location -LiteralPath $Directory
    try {
        & $File @Arguments *> (Join-Path $logs "$Name.log")
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    if ($code -ne 0) { throw "$Name failed (exit $code). Check $logs\$Name.log." }
}

function Test-Docker {
    $ErrorActionPreference = 'Continue'
    & $docker info --format '{{.ServerVersion}}' *> $null
    return $LASTEXITCODE -eq 0
}

function Test-Java {
    try {
        $result = Invoke-RestMethod 'http://127.0.0.1:8080/actuator/health' -TimeoutSec 3
        return $result.status -eq 'UP'
    } catch { return $false }
}

function Test-Agent {
    try { return (Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 3).status -eq 'ok' }
    catch { return $false }
}

function Test-Es {
    try {
        $info = Invoke-RestMethod 'http://127.0.0.1:9200/' -TimeoutSec 3
        $health = Invoke-RestMethod 'http://127.0.0.1:9200/_cluster/health?wait_for_status=yellow&timeout=1s' -TimeoutSec 3
        return $null -ne $info.version.number -and $health.status -in @('yellow','green') -and !$health.timed_out
    } catch { return $false }
}

function Test-Frontend {
    try {
        $result = Invoke-RestMethod 'http://127.0.0.1:3000/api/article/list?page=1&size=1' -TimeoutSec 3
        $page = Invoke-WebRequest 'http://127.0.0.1:3000/' -UseBasicParsing -TimeoutSec 3
        return $result.code -eq 200 -and $page.Content -match 'id="app"'
    } catch { return $false }
}
function Test-Gateway {
    try { return (Invoke-RestMethod 'http://127.0.0.1:8090/api/article/list?page=1&size=1' -TimeoutSec 3).code -eq 200 }
    catch { return $false }
}
function Get-NacosBuildInputs {
    Get-Item -LiteralPath (Join-Path $root 'service-discovery-common/pom.xml')
    Get-ChildItem -LiteralPath (Join-Path $root 'service-discovery-common/src/main') -File -Recurse
}
function Test-MediaJarFresh {
    if (!(Test-Path -LiteralPath $mediaJar -PathType Leaf)) { return $false }
    $modified = (Get-Item -LiteralPath $mediaJar).LastWriteTimeUtc
    $files = @(Get-NacosBuildInputs)
    foreach ($module in @('auth-common', 'services/media-service')) {
        $files += Get-ChildItem -LiteralPath (Join-Path $root "$module/src/main") -File -Recurse
        $files += Get-Item -LiteralPath (Join-Path $root "$module/pom.xml")
    }
    $files += Get-Item -LiteralPath (Join-Path $root 'pom.xml')
    return !($files | Where-Object { $_.LastWriteTimeUtc -gt $modified } | Select-Object -First 1)
}
function Test-GatewayJarFresh {
    if (!(Test-Path -LiteralPath $gatewayJar -PathType Leaf)) { return $false }
    $modified=(Get-Item -LiteralPath $gatewayJar).LastWriteTimeUtc
    $files=@(Get-ChildItem -LiteralPath (Join-Path $root 'services\gateway\src') -File -Recurse)
    $files+=Get-Item -LiteralPath (Join-Path $root 'services\gateway\pom.xml')
    $files+=Get-Item -LiteralPath (Join-Path $root 'pom.xml'),(Join-Path $root 'auth-common\pom.xml')
    $files+=Get-ChildItem -LiteralPath (Join-Path $root 'auth-common\src\main') -File -Recurse
    $files+=Get-NacosBuildInputs
    return @($files | Where-Object { $_.LastWriteTimeUtc -gt $modified }).Count -eq 0
}
function Test-AuthJarFresh {
    $path=Join-Path $root 'services\auth-service\target\easyjob-auth-0.0.1-SNAPSHOT.jar'
    if(!(Test-Path -LiteralPath $path -PathType Leaf)){return $false}
    $modified=(Get-Item -LiteralPath $path).LastWriteTimeUtc
    $files=@(Get-ChildItem -LiteralPath (Join-Path $root 'services\auth-service\src\main') -File -Recurse)
    $files+=Get-ChildItem -LiteralPath (Join-Path $root 'auth-common\src\main') -File -Recurse
    $files+=Get-Item -LiteralPath (Join-Path $root 'services\auth-service\pom.xml')
    $files+=Get-Item -LiteralPath (Join-Path $root 'pom.xml'),(Join-Path $root 'auth-common\pom.xml')
    $files+=Get-NacosBuildInputs
    return @($files|Where-Object {$_.LastWriteTimeUtc -gt $modified}).Count -eq 0
}
function Test-ExcelJarFresh {
    if (!(Test-Path -LiteralPath $excelJar -PathType Leaf)) { return $false }
    $modified = (Get-Item -LiteralPath $excelJar).LastWriteTimeUtc
    $files = @(Get-ChildItem -LiteralPath (Join-Path $excelRoot 'src\main') -File -Recurse)
    $files += Get-Item -LiteralPath (Join-Path $excelRoot 'pom.xml')
    $files += Get-Item -LiteralPath (Join-Path $root 'pom.xml')
    return @($files | Where-Object { $_.LastWriteTimeUtc -gt $modified }).Count -eq 0
}

function Test-IndexJarFresh {
    if (!(Test-Path -LiteralPath $indexJar -PathType Leaf)) { return $false }
    $modified = (Get-Item -LiteralPath $indexJar).LastWriteTimeUtc
    $files = @(Get-ChildItem -LiteralPath (Join-Path $indexRoot 'src\main'),$indexContract -File -Recurse)
    $files += Get-Item -LiteralPath (Join-Path $indexRoot 'pom.xml')
    $files += Get-Item -LiteralPath (Join-Path $root 'pom.xml'),(Join-Path $root 'search-index-common\pom.xml')
    $files += Get-NacosBuildInputs
    return @($files | Where-Object { $_.LastWriteTimeUtc -gt $modified }).Count -eq 0
}

function Start-RedisContainer([string]$Name, [int]$Port, [string]$Volume, [switch]$Checkpoint) {
    if (Test-Port $Port) { Write-Step "Redis :$Port already listening; verifying protocol below."; return }
    $existing = @(& $docker ps -a --format '{{.Names}}')
    if ($LASTEXITCODE -ne 0) { throw 'Cannot list Docker containers.' }
    if ($existing -contains $Name) {
        & $docker start $Name | Out-Null
    } else {
        $arguments = @('run','-d','--name',$Name,'--restart','unless-stopped',
            '-p',"127.0.0.1:${Port}:6379",'-v',"${Volume}:/data")
        if ($Checkpoint) {
            $arguments += @('--entrypoint','redis-server',$image,'--dir','/data','--appendonly','yes',
                '--protected-mode','no','--loadmodule','/opt/redis-stack/lib/redisearch.so',
                '--loadmodule','/opt/redis-stack/lib/rejson.so')
        } else { $arguments += $image }
        & $docker @arguments | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { throw "Redis container $Name failed to start." }
    Wait-Ready "Redis-$Port" { Test-Port $Port }
}

function Test-JarFresh {
    if (!(Test-Path -LiteralPath $jar -PathType Leaf)) { return $false }
    $modified = (Get-Item -LiteralPath $jar).LastWriteTimeUtc
    $sources = @(Get-ChildItem -LiteralPath (Join-Path $blogRoot 'src\main') -Recurse -File)
    $sources += Get-Item -LiteralPath (Join-Path $blogRoot 'pom.xml')
    $sources += Get-Item -LiteralPath (Join-Path $root 'pom.xml'),(Join-Path $root 'auth-common\pom.xml'),(Join-Path $root 'search-index-common\pom.xml')
    $sources += Get-ChildItem -LiteralPath (Join-Path $root 'contracts') -Recurse -File
    $sources += Get-ChildItem -LiteralPath (Join-Path $root 'auth-common\src\main') -Recurse -File
    $sources += Get-ChildItem -LiteralPath $indexContract -Recurse -File
    $sources += Get-NacosBuildInputs
    return @($sources | Where-Object { $_.LastWriteTimeUtc -gt $modified }).Count -eq 0
}

function Check-Prerequisites {
    $required = @($python, "$JavaHome\bin\java.exe", $Node,
        "$ElasticsearchHome\bin\elasticsearch.bat", "$RabbitHome\sbin\rabbitmq-server.bat",
        (Join-Path $blogRoot 'src\main\resources\application.yml'), (Join-Path $root 'services\python-agent\.env'),
        (Join-Path $root 'frontend\node_modules\vite\bin\vite.js'))
    if (!$SkipBuild) { $required += $Maven }
    if (!(Test-Port 6379) -or !(Test-Port 6380) -or !(Test-Port 9848)) { $required += @($docker,$desktop) }
    foreach ($path in $required) {
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing prerequisite: $path. See docs/architecture/project-overview.md (Windows launcher)." }
    }
    if ($Build -and $SkipBuild) { throw 'Use -Build or -SkipBuild, not both.' }
    if ($SkipBuild -and !(Test-Path -LiteralPath $jar)) { throw 'No existing Java JAR. Run without -SkipBuild first.' }
    if (($Build -or $Reindex) -and (Test-Port 8080)) { throw 'Java is already running. Stop the verified project Java process before -Build/-Reindex.' }
    if ($Build -and (Test-Port 8084)) { throw 'Search index is already running. Stop the verified project search index process before -Build.' }
    if ($startExcel -and $Build -and (Test-Port 8083)) { throw 'Excel is already running. Stop the verified project Excel process before -Build.' }
    if ($Migrate -and ((Test-Port 8080) -or (Test-Port 8000) -or (Test-Port 8083))) { throw 'Stop Blog, Agent, and Excel before requesting -Migrate.' }
}

# Serialize launchers for this checkout; repeated double-clicks never launch competing stacks.
$hash = [Security.Cryptography.SHA256]::Create()
try { $identity = ([BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToLowerInvariant())))).Replace('-','') }
finally { $hash.Dispose() }
$mutex = [Threading.Mutex]::new($false, "Local\EasyJobStart_$identity")
$ownsMutex = $false
try {
    try { $ownsMutex = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $ownsMutex = $true }
    if (!$ownsMutex) { Write-Host 'Another launcher is already starting this checkout. Check its window.'; return }
    Check-Prerequisites
    if ($Check) {
        Write-Host 'Prerequisites found. Check mode does not start services, build, or change database/configuration.'
        foreach ($port in @(3306,6379,6380,5672,9200,8848,9848,8090,8080,8083,8084,8085,8000,20881,50051,3000)) { Write-Host (':{0} listening={1}' -f $port,(Test-Port $port)) }
        Write-Host ('Java build needed when stopped: ' + !(Test-JarFresh))
        if ($PSBoundParameters.ContainsKey('BlogVirtualThreads')) {
            Write-Host "Blog HTTP virtual threads override: $BlogVirtualThreads"
        } else {
            Write-Host 'Blog HTTP virtual threads: enabled by default; see Blog runtime configuration for overrides.'
        }
        Write-Host ('Search index build needed when stopped: ' + !(Test-IndexJarFresh))
        Write-Host "Excel startup enabled: $startExcel"
        if (!$SkipMedia) { Write-Host ('Media build needed when stopped: ' + !(Test-MediaJarFresh)) }
        if ($startExcel) { Write-Host ('Excel build needed when stopped: ' + !(Test-ExcelJarFresh)) }
        return
    }
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    $env:JAVA_HOME = $JavaHome
    $env:Path = "$JavaHome\bin;$(Split-Path -Parent $Node);$env:Path"
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    . (Join-Path $PSScriptRoot 'python-tracing.ps1')
    Set-PythonTracingEnvironment
    Write-Step 'Java OpenTelemetry tracing enabled for auth, blog, gateway and search index.'
    Invoke-Logged 'python-dependencies' $python @('-c','import uvicorn, yaml, redis, aio_pika, httpx, databases, grpc, langgraph.checkpoint.redis; from v2.nacos import NacosNamingService; from app.services import tracing') (Join-Path $root 'services/python-agent')

    Write-Step '1/7 Checking MySQL.'
    if (!(Test-Port 3306)) {
        $service = Get-Service -Name $MySqlService -ErrorAction SilentlyContinue
        if ($null -eq $service) { throw "MySQL :3306 is stopped and service '$MySqlService' was not found. Set -MySqlService to your installed service." }
        try { Start-Service -Name $MySqlService }
        catch { throw "Cannot start service $MySqlService. Start MySQL once as administrator, then run this launcher again." }
        Wait-Ready 'mysql' { Test-Port 3306 }
    }
    if (!(Test-Path -LiteralPath $runtime) -or !(Test-Path -LiteralPath $gatewayRuntime)) {
        Write-Step 'Preparing missing local runtime configuration (secrets are not printed).'
        Invoke-Logged 'prepare-local' $python @('scripts\prepare-local.py') $root
    }
    if ($startExcel) {
        Invoke-Logged 'prepare-excel' $python @('scripts\prepare-local.py','--excel') $root
    }
    Invoke-Logged 'prepare-search-index' $python @('scripts\prepare-local.py','--search-index') $root

    Write-Step '2/7 Starting cache Redis and Checkpoint Redis.'
    if (!(Test-Port 6379) -or !(Test-Port 6380)) {
        if (!(Test-Docker)) {
            Write-Step 'Starting Docker Desktop; first startup may take a few minutes.'
            Start-Process -FilePath $desktop -WindowStyle Hidden | Out-Null
            Wait-Ready 'Docker' { Test-Docker }
        }
        Start-RedisContainer 'easyjob-cache-redis' 6379 'easyjob-cache-data'
        Start-RedisContainer 'easyjob-checkpoint-redis' 6380 'easyjob-checkpoint-data' -Checkpoint
    }
    Invoke-Logged 'dependency-health' $python @('scripts\local-dependency-health.py') $root
    Write-Step 'Starting and verifying authenticated Nacos.'
    if (!(Test-Docker)) {
        Start-Process -FilePath $desktop -WindowStyle Hidden | Out-Null
        Wait-Ready 'Docker' { Test-Docker }
    }
    Invoke-Logged 'prepare-nacos' $python @('scripts\prepare-local.py','--nacos') $root
    . (Join-Path $PSScriptRoot 'local-nacos.ps1')
    Set-LocalNacosEnvironment $root
    $nacosCompose = @('compose','--env-file','temp/.env.nacos-local','-p','easyjob-local-nacos','-f','deploy/nacos.yml','-f','deploy/nacos-local.yml')
    Invoke-Logged 'nacos-start' $docker ($nacosCompose + @('up','-d','--wait','--wait-timeout','120','nacos')) $root
    Invoke-Logged 'nacos-login' $docker ($nacosCompose + @('run','--rm','nacos-init')) $root
    if ($Tracing) {
        Write-Step 'Starting OpenTelemetry Collector and Jaeger.'
        if (!(Test-Docker)) {
            Start-Process -FilePath $desktop -WindowStyle Hidden | Out-Null
            Wait-Ready 'Docker' { Test-Docker }
        }
        Invoke-Logged 'tracing-compose' $docker @('compose','-f','deploy/observability/compose.yaml','up','-d') $root
        Wait-Ready 'Collector' { Test-Port 14318 }
        Wait-Ready 'Jaeger' { Test-Port 16686 }
    }
    if ($Migrate) {
        Write-Step 'Applying explicitly requested database migrations.'
        Invoke-Logged 'database-migration' $python @('-m','app.migrate') (Join-Path $root 'services/python-agent')
        if (Test-Path -LiteralPath (Join-Path $root 'temp\auth-database-users.json') -PathType Leaf) {
            Write-Step 'Refreshing local runtime permissions for space customization, Excel, favorites and account actions.'
            Invoke-Logged 'blog-db-grants' $python @('scripts\provision-auth-database.py','--refresh-space-grants','--refresh-excel-grants','--refresh-favorite-grants','--refresh-action-grants','--refresh-video-grants') $root
        }
    }
    if ($startExcel) {
        try { Invoke-Logged 'excel-db-check' $python @('scripts\prepare-local.py','--check-excel-db') $root }
        catch {
            throw "$($_.Exception.Message) If Excel migrations are missing, stop Blog, Agent, and Excel and start the launcher with -Migrate."
        }
    }

    Write-Step '3/7 Starting Elasticsearch.'
    $esProcess = $null
    if (!(Test-Port 9200)) {
        Invoke-Logged 'chinese-analysis-install' $python @('scripts\install-chinese-analysis.py','--es-home',$ElasticsearchHome) $root
        $env:ES_JAVA_HOME = $JavaHome
        $env:ES_JAVA_OPTS = '-Xms1g -Xmx1g'
        $esProcess = Start-Hidden 'elasticsearch' "$env:WINDIR\System32\cmd.exe" `
            ('/d /s /c ""' + "$ElasticsearchHome\bin\elasticsearch.bat" + '""') $ElasticsearchHome
    }
    Wait-Ready 'elasticsearch' { Test-Es } $esProcess

    Write-Step '4/7 Starting RabbitMQ.'
    $rabbitProcess = $null
    if (!(Test-Port 5672)) {
        $rabbitProcess = Start-Hidden 'rabbitmq' "$env:WINDIR\System32\cmd.exe" `
            ('/d /s /c ""' + "$RabbitHome\sbin\rabbitmq-server.bat" + '""') "$RabbitHome\sbin"
    }
    Wait-Ready 'rabbitmq' { Test-Port 5672 } $rabbitProcess

    Write-Step '5/7 Starting Java backend.'
    Write-Step 'Starting independent authentication service.'
    $authJar=Join-Path $root 'services\auth-service\target\easyjob-auth-0.0.1-SNAPSHOT.jar'
    if (!(Test-Port 8081)) {
        if ($Build -or (!$SkipBuild -and !(Test-AuthJarFresh))) {Invoke-Logged 'auth-package' $Maven @('-q','-pl','services/auth-service','-am','-DskipTests','package') $root}
        if(!(Test-Path -LiteralPath $authJar)){throw 'Auth JAR missing; build services/auth-service/pom.xml first.'}
        $authArguments = ($authTracingArguments -join ' ') + ' -jar services\auth-service\target\easyjob-auth-0.0.1-SNAPSHOT.jar --spring.profiles.include=tracing --spring.config.additional-location=file:./temp/auth-runtime.yml'
        $authProcess=Start-Hidden 'auth' "$JavaHome\bin\java.exe" $authArguments $root
        Wait-Ready 'auth' {try{(Invoke-RestMethod 'http://127.0.0.1:8081/actuator/health' -TimeoutSec 3).status -eq 'UP'}catch{$false}} $authProcess
    }
    $javaProcess = $null
    if (Test-Port 8080) {
        if (!(Test-Java)) { throw 'Port 8080 is occupied but the EasyJob article API is unhealthy. Check logs/java.*.log; no process was stopped.' }
        Write-Step 'Java already running; keeping it. Source changes require a separate restart.'
    } else {
        if ($Build -or (!$SkipBuild -and !(Test-JarFresh))) {
            Write-Step 'Building updated Java sources. Progress: logs/maven-package.log.'
            # Protocol/source deletions leave obsolete generated sources and classes
            # behind during incremental package. Clean only this launcher's output.
            Invoke-Logged 'maven-package' $Maven @('-q','-pl','services/blog-service','-am','-DskipTests','-Deasyjob.build.directory=target/local-launcher','clean','package') $root
            Copy-Item -LiteralPath (Join-Path $blogRoot 'target\local-launcher\easyjob-0.0.1-SNAPSHOT.jar') -Destination $jar -Force
        }
        $arguments = ($blogTracingArguments -join ' ') + ' -jar services\blog-service\target\easyjob-0.0.1-SNAPSHOT.jar --server.address=127.0.0.1 --spring.profiles.include=tracing --spring.config.additional-location=file:./temp/application-runtime.yml,file:./temp/search-index-blog.yml'
        if (Test-Path -LiteralPath $excelRuntime) { $arguments += ',file:./temp/excel-runtime.yml' }
        if ($PSBoundParameters.ContainsKey('BlogVirtualThreads')) {
            $threadMode = $BlogVirtualThreads.IsPresent.ToString().ToLowerInvariant()
            $arguments += " --easyjob.blog.http.virtual.enabled=$threadMode"
            Write-Step "Blog HTTP virtual threads override: $threadMode"
        }
        if ($Reindex) { $arguments += ' --rag.reindex.enabled=true' }
        $javaProcess = Start-Hidden 'java' "$JavaHome\bin\java.exe" $arguments $root
        Wait-Ready 'java' { Test-Java } $javaProcess -SpringBoot
    }

    Write-Step 'Starting search index service.'
    $indexProcess = $null
    if (!(Test-Port 8084)) {
        if ($Build -or (!$SkipBuild -and !(Test-IndexJarFresh))) {
            Invoke-Logged 'search-index-package' $Maven @('-q','-pl','services/search-index-service','-am','-DskipTests','package') $root
        }
        if (!(Test-Path -LiteralPath $indexJar -PathType Leaf)) { throw 'Search index JAR missing. Run without -SkipBuild first.' }
        $indexArguments = ($indexTracingArguments -join ' ') + ' -jar services\search-index-service\target\easyjob-search-index-0.0.1-SNAPSHOT.jar --spring.config.additional-location=file:./temp/search-index-blog.yml,file:./temp/search-index-runtime.yml'
        $indexProcess = Start-Hidden 'search-index' "$JavaHome\bin\java.exe" $indexArguments $root
    }
    Wait-Ready 'search-index' {
        try { (Invoke-RestMethod 'http://127.0.0.1:8084/actuator/health' -TimeoutSec 3).status -eq 'UP' }
        catch { $false }
    } $indexProcess

    if ($startExcel) {
        Write-Step 'Starting Excel export service.'
        try { Invoke-Logged 'excel-blog-check' $python @('scripts\prepare-local.py','--check-excel-blog') $root }
        catch {
            throw "$($_.Exception.Message) If the existing Blog has not loaded the Excel configuration, run scripts/restart-java.ps1, then run the launcher again."
        }
        $excelProcess = $null
        if (!(Test-Port 8083)) {
            if ($Build -or (!$SkipBuild -and !(Test-ExcelJarFresh))) {
                Invoke-Logged 'excel-package' $Maven @('-q','-pl','services/excel-service','-am','-DskipTests','package') $root
            }
            if (!(Test-Path -LiteralPath $excelJar)) { throw 'Excel JAR missing. Run without -SkipBuild first.' }
            $excelArguments = ($excelTracingArguments -join ' ') + ' -jar services\excel-service\target\easyjob-excel-0.0.1-SNAPSHOT.jar --server.port=8083 --server.address=127.0.0.1 --spring.config.additional-location=file:./temp/excel-runtime.yml'
            $excelProcess = Start-Hidden 'excel' "$JavaHome\bin\java.exe" $excelArguments $root
        }
        try {
            Wait-Ready 'excel queue' {
                try { (Invoke-RestMethod 'http://127.0.0.1:8083/actuator/health' -TimeoutSec 3).status -eq 'UP' }
                catch { $false }
            } $excelProcess
        } catch {
            throw "Excel queue did not become healthy. Check logs/excel.out.log and logs/excel.err.log."
        }
        Invoke-Logged 'excel-worker-check' $python @('scripts\prepare-local.py','--check-excel-worker') $root
        Write-Step 'excel ready. Blog and Excel both accept the local service key.'
    } else {
        Write-Step 'Skipping Excel export service startup.'
    }

    Write-Step '6/7 Starting Python Agent.'
    $agentProcess = $null
    if (!(Test-Port 8000)) {
        $previousAgentRuntime=$env:EASYJOB_AGENT_RUNTIME
        try {
            $env:EASYJOB_AGENT_RUNTIME='true'
            $agentProcess = Start-Hidden 'python' $python '-m uvicorn app.main:app --host 127.0.0.1 --port 8000' (Join-Path $root 'services/python-agent')
        } finally { $env:EASYJOB_AGENT_RUNTIME=$previousAgentRuntime }
    }
    Wait-Ready 'python' { Test-Agent } $agentProcess

    $mediaProcess = $null
    if (!$SkipMedia -and (Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
        if (Test-Path -LiteralPath (Join-Path $root 'var/media/minio-local.json')) {
            . (Join-Path $PSScriptRoot 'local-minio.ps1')
            Start-EasyJobMinio $root
        }
        if (!(Test-Port 8085)) {
            Invoke-Logged 'prepare-media' $python @('scripts\prepare-media.py') $root
            if ($Build -or (!$SkipBuild -and !(Test-MediaJarFresh))) {
                Invoke-Logged 'media-package' $Maven @('-q','-pl','services/media-service','-am','-DskipTests','package') $root
            }
            if (!(Test-Path -LiteralPath $mediaJar)) { throw 'Media JAR missing. Run without -SkipBuild first.' }
            [string[]]$mediaTrace = @(Get-JavaTracingArguments -ProjectRoot $root -ServiceName 'easyjob-media')
            $mediaArgs = ($mediaTrace -join ' ') + ' -jar services\media-service\target\easyjob-media-0.0.1-SNAPSHOT.jar --spring.config.additional-location=file:./temp/media-runtime.yml'
            $mediaProcess = Start-Hidden 'media' "$JavaHome\bin\java.exe" $mediaArgs $root
        }
        Wait-Ready 'media' {
            try {
                $health = Invoke-RestMethod 'http://127.0.0.1:8085/health' -TimeoutSec 3
                $health.service -eq 'media' -and $health.runtime -eq 'java' -and $health.status -eq 'UP'
            } catch { $false }
        } $mediaProcess
    } elseif (!$SkipMedia) {
        Write-Warning 'Media service skipped. Add ffmpeg and ffprobe to PATH to enable private media.'
    }
    Write-Step 'Starting API gateway.'
    $gatewayProcess=$null
    if (!(Test-Port 8090)) {
        if (!$SkipBuild -and !(Test-GatewayJarFresh)) {
            Invoke-Logged 'gateway-package' $Maven @('-B','-pl','services/gateway','-am','-DskipTests','package') $root
        }
        if (!(Test-Path -LiteralPath $gatewayJar)) { throw 'Gateway JAR missing; build services/gateway/pom.xml first.' }
        $gatewayArguments = ($gatewayTracingArguments -join ' ') + ' -jar services\gateway\target\easyjob-gateway-0.0.1-SNAPSHOT.jar --spring.profiles.include=tracing --spring.config.additional-location=file:./temp/gateway-runtime.yml'
        $gatewayProcess=Start-Hidden 'gateway' "$JavaHome\bin\java.exe" $gatewayArguments $root
    }
    Wait-Ready 'gateway' { Test-Gateway } $gatewayProcess

    Write-Step '7/7 Starting frontend.'
    $frontendProcess = $null
    if (!(Test-Port 3000)) {
        $frontendProcess = Start-Hidden 'frontend' $Node 'node_modules\vite\bin\vite.js --host 127.0.0.1 --port 3000 --strictPort' (Join-Path $root 'frontend')
    }
    Wait-Ready 'frontend' { Test-Frontend } $frontendProcess
    Write-Host ''
    Write-Host 'READY: http://127.0.0.1:3000' -ForegroundColor Green
    Write-Host 'Gateway: :8090   Nacos: :8848 / :9848   Java: :8080   Agent: :8000   RPC: :20881 / :50051   Logs: logs/'
    if ($startExcel) { Write-Host 'Excel: :8083   Logs: logs/excel.*.log' }
    Write-Host 'Search index: :8084   Logs: logs/search-index.*.log'
    if ($mediaProcess -or (!$SkipMedia -and (Test-Port 8085))) { Write-Host 'Private media: :8085   Logs: logs/media.*.log' }
    if ($Tracing) { Write-Host 'Jaeger: http://127.0.0.1:16686   OTLP/HTTP: :14318' }
    Write-Host 'Services run in the background. Closing this launcher does not stop them.'
    if ($OpenBrowser) { Start-Process 'http://127.0.0.1:3000' | Out-Null }
} finally {
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
if ($KeepAlive) { while ($true) { Start-Sleep -Seconds 30 } }
