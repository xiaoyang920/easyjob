function Set-LocalNacosEnvironment([string]$ProjectRoot) {
    $python = Join-Path $ProjectRoot 'services/python-agent/.venv/Scripts/python.exe'
    $registry = Join-Path $ProjectRoot 'temp/.env.nacos-local'
    $reader = 'from dotenv import dotenv_values; import json, sys; print(json.dumps(dotenv_values(sys.argv[1])))'
    if (!(Test-Path -LiteralPath $registry -PathType Leaf)) {
        throw 'Local Nacos configuration is missing. Start the project before restarting individual services.'
    }
    $encoded = & $python -c $reader $registry
    if ($LASTEXITCODE -ne 0) { throw 'Could not read local Nacos settings.' }
    $settings = $encoded | ConvertFrom-Json
    foreach ($key in @('EASYJOB_NACOS_USERNAME','EASYJOB_NACOS_PASSWORD','EASYJOB_NACOS_NAMESPACE','EASYJOB_NACOS_GROUP')) {
        $value = $settings.$key
        if ($value -and ![Environment]::GetEnvironmentVariable($key, 'Process')) {
            [Environment]::SetEnvironmentVariable($key, $value, 'Process')
        }
    }
    if (!$env:EASYJOB_NACOS_PASSWORD) { throw 'Configure the existing local Nacos password in temp/.env.nacos-local.' }
    $env:SERVICE_DISCOVERY_ENABLED = 'true'
    if (!$env:EASYJOB_NACOS_ADVERTISE_IP) { $env:EASYJOB_NACOS_ADVERTISE_IP = '127.0.0.1' }
}
