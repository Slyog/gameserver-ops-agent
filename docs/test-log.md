# Test Log

## Run #1

Commands:

```powershell
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops logs asa-local
python -m asa_ops stop asa-local
```

Start Script:

```powershell
$ErrorActionPreference = 'Stop'
cd 'C:\asa-server\ShooterGame\Binaries\Win64'
$arguments = 'TheIsland_WP?SessionName=My ASA Test Server?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015'
$pidPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\server.pid'
$logPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\server.log'
$errPath = 'C:\Users\slyse\Documents\gameserver-ops-agent\.generated\asa-local\server.err.log'
if (!(Test-Path '.\ArkAscendedServer.exe')) { throw 'ASA server executable not found: .\ArkAscendedServer.exe' }
# .\ArkAscendedServer.exe $arguments
$process = Start-Process -FilePath '.\ArkAscendedServer.exe' -ArgumentList $arguments -PassThru -RedirectStandardOutput $logPath -RedirectStandardError $errPath
$process.Id | Set-Content -Path $pidPath -Encoding ascii
Write-Host "Started ASA server process $($process.Id)"
```

Result:

- `generate` wrote `.generated\asa-local\start.ps1`.
- `start` attempted to launch the local Windows ASA server.
- The server did not start because `C:\asa-server\ShooterGame\Binaries\Win64` does not exist on this machine.
- `logs` found no captured logs.
- `stop` found no PID file.

Logs:

```text
[logs] profile=asa-local -> no logs found
```

Relevant failure output:

```text
[start] profile=asa-local -> launching process
failed to start server: cd : Der Pfad "C:\asa-server\ShooterGame\Binaries\Win64" kann nicht gefunden werden, da er nicht vorhanden ist.
```

Verdict:

FAIL
