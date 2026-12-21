param(
    [switch]$Build,
    [switch]$Up
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if ($Build) {
    docker build -f Dockerfile.sender -t dbslowgen-framework .
}

if ($Up) {
    docker compose -f deploy/docker-compose.yml up --build
}
