# Dot-source from the launcher. Keeps credentials and storage outside the repository index.
function Start-EasyJobMinio([string]$ProjectRoot) {
    $binary = Join-Path $ProjectRoot 'temp\media-bin\minio.exe'
    $mc = Join-Path $ProjectRoot 'temp\media-bin\mc.exe'
    $data = Join-Path $ProjectRoot 'var\media\minio'
    $config = Join-Path $ProjectRoot 'var\media\minio-local.json'
    if (!(Test-Path -LiteralPath $binary) -or !(Test-Path -LiteralPath $mc)) {
        throw 'Install MinIO and mc in temp/media-bin before starting managed MinIO.'
    }
    $python = Join-Path $ProjectRoot 'services\python-agent\.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $config)) {
        if (Test-Path -LiteralPath $data) { throw 'Restore existing MinIO credentials before starting.' }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $config) | Out-Null
        & $python -c "import json,secrets,sys; json.dump(dict(root=secrets.token_hex(32),secret=secrets.token_hex(24)),open(sys.argv[1],'x'))" $config
        if ($LASTEXITCODE) { throw 'Failed to prepare local MinIO settings.' }
    }
    $listener = Get-NetTCPConnection -LocalPort 19000 -LocalAddress '127.0.0.1' -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $instance = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
        if ($instance.ExecutablePath -ne $binary -or !$instance.CommandLine.Contains($data)) {
            throw 'Another service occupies the local MinIO port.'
        }
    } else {
        $credentials = Get-Content -LiteralPath $config -Raw | ConvertFrom-Json
        $priorUser = $env:MINIO_ROOT_USER
        $priorPassword = $env:MINIO_ROOT_PASSWORD
        try {
            $env:MINIO_ROOT_USER = 'easyjob-local-admin'
            $env:MINIO_ROOT_PASSWORD = $credentials.root
            $proc = Start-Process -FilePath $binary -WorkingDirectory $ProjectRoot -WindowStyle Hidden -ArgumentList ('server "' + $data + '" --address 127.0.0.1:19000 --console-address 127.0.0.1:19001') -RedirectStandardOutput (Join-Path $ProjectRoot 'logs\minio.out.log') -RedirectStandardError (Join-Path $ProjectRoot 'logs\minio.err.log') -PassThru
        } finally {
            $env:MINIO_ROOT_USER = $priorUser
            $env:MINIO_ROOT_PASSWORD = $priorPassword
        }
    }
    for ($i=0; $i -lt 40; $i++) {
        try {
            $probe = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:19000/minio/health/ready' -TimeoutSec 2
            if ($probe.StatusCode -eq 200) { return }
        } catch {}
        if ($proc -and $proc.HasExited) { break }
        Start-Sleep -Milliseconds 750
    }
    throw 'MinIO unavailable. Check logs/minio.err.log.'
}
