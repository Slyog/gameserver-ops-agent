$ErrorActionPreference = 'Stop'
cd 'C:\asa-server\ShooterGame\Binaries\Win64'
$arguments = 'TheIsland_WP?SessionName=My ASA Test Server?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015'
$processPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\process.json'
$logPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\server.log'
$errPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\server.err.log'
if (!(Test-Path '.\ArkAscendedServer.exe')) { throw 'ASA server executable not found: .\ArkAscendedServer.exe' }
# .\ArkAscendedServer.exe $arguments
$process = Start-Process -FilePath '.\ArkAscendedServer.exe' -ArgumentList $arguments -PassThru -RedirectStandardOutput $logPath -RedirectStandardError $errPath
'{' | Set-Content -Path $processPath -Encoding ascii
'  "pid": ' + $process.Id | Add-Content -Path $processPath -Encoding ascii
'}' | Add-Content -Path $processPath -Encoding ascii
Write-Host "Started ASA server process $($process.Id)"
