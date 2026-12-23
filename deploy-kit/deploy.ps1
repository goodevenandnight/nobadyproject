<#
.SYNOPSIS
    nobady 部署入口（Windows PowerShell，使用系统自带 OpenSSH）

.DESCRIPTION
    上传 remote-deploy.sh 到目标机，并通过 ssh -t + sudo 执行部署。
    不保存、不写死任何 SSH / sudo 密码，密码由 ssh、scp、sudo 在终端提示输入。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\deploy.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\deploy.ps1 -TargetUser admin -IdentityFile C:\Users\me\.ssh\id_ed25519
#>
[CmdletBinding()]
param(
    [string]$TargetHost = "10.0.2.199",
    [string]$TargetUser = "ubuntu",
    [int]$Port = 22,
    [string]$IdentityFile = ""
)

$ErrorActionPreference = "Stop"
$RemoteScript = "/tmp/nobady-remote-deploy.sh"
$LocalScript = Join-Path $PSScriptRoot "remote-deploy.sh"

function Fail([string]$Message) {
    Write-Host "[错误] $Message" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path -LiteralPath $LocalScript)) {
    Fail "缺少 remote-deploy.sh（应与 deploy.ps1 在同一目录）"
}
if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
    Fail "未找到 ssh.exe，请启用 Windows 可选功能 OpenSSH Client（设置 → 应用 → 可选功能）"
}
if (-not (Get-Command scp -ErrorAction SilentlyContinue)) {
    Fail "未找到 scp.exe，请启用 Windows 可选功能 OpenSSH Client"
}
if ($TargetHost -notmatch '^[A-Za-z0-9._-]+$') {
    Fail "TargetHost 含非法字符：$TargetHost"
}
if ($TargetUser -notmatch '^[A-Za-z0-9._-]+$') {
    Fail "TargetUser 含非法字符：$TargetUser"
}
if ($Port -lt 1 -or $Port -gt 65535) {
    Fail "Port 非法：$Port"
}
if ($IdentityFile -ne "" -and -not (Test-Path -LiteralPath $IdentityFile)) {
    Fail "IdentityFile 不存在：$IdentityFile"
}

$sshArgs = @(
    "-p", "$Port",
    "-o", "ConnectTimeout=10",
    "-o", "ServerAliveInterval=30",
    "-o", "ServerAliveCountMax=6"
)
$scpArgs = @("-P", "$Port", "-o", "ConnectTimeout=10")

if ($IdentityFile -ne "") {
    $sshArgs += @("-i", $IdentityFile)
    $scpArgs += @("-i", $IdentityFile)
}

$Remote = "$TargetUser@$TargetHost"

Write-Host "============================================================"
Write-Host " nobady 部署入口"
Write-Host "------------------------------------------------------------"
Write-Host " 目标主机 : $Remote`:$Port"
Write-Host " 代码仓库 : https://github.com/goodevenandnight/nobadyproject.git (main)"
Write-Host " 访问方式 : http://$TargetHost`:3000"
Write-Host " 说明     : SSH / sudo 密码由终端提示输入，脚本不保存密码"
Write-Host "============================================================"
Write-Host ""

Write-Host "[1/3] 测试 SSH 连接（首次需确认主机指纹）..."
& ssh @sshArgs $Remote "echo connection-ok"
if ($LASTEXITCODE -ne 0) {
    Fail "SSH 连接失败：请确认主机可达、$TargetUser 用户存在、端口 $Port 开放，或通过 -TargetUser 指定用户"
}

Write-Host "[2/3] 上传 remote-deploy.sh 到 $Remote`:$RemoteScript ..."
& scp @scpArgs $LocalScript "${Remote}:$RemoteScript"
if ($LASTEXITCODE -ne 0) {
    Fail "上传失败：请检查 $TargetUser 对 /tmp 的写权限，或改用 -IdentityFile 认证"
}

Write-Host "[3/3] 在目标机执行部署（sudo 可能提示输入密码）..."
Write-Host ""
$sshTtyArgs = $sshArgs + @("-t")
& ssh @sshTtyArgs $Remote "sudo bash $RemoteScript"

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[错误] 远程部署失败。排查建议：" -ForegroundColor Red
    Write-Host "  1. 登录目标机查看日志：sudo ls -lt /opt/nobady/logs/ | head"
    Write-Host "  2. 查看容器状态：cd /opt/nobady/app/deploy && sudo docker compose ps"
    Write-Host "  3. 查看服务日志：cd /opt/nobady/app/deploy && sudo docker compose logs --tail=100 backend worker frontend"
    Write-Host "  4. 修复后重新运行本脚本即可（脚本幂等，会保留 deploy/.env 与数据卷）"
    exit 1
}

Write-Host ""
Write-Host "[完成] 部署脚本执行结束。浏览器访问：http://$TargetHost`:3000" -ForegroundColor Green
