$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
docker run --rm dbslowgen-framework doctor
docker run --rm dbslowgen-framework plan --scenario smoke
