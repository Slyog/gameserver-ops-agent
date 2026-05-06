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

## Run #2

Goal:

Install ASA via SteamCMD using `asa_ops install`.

Commands:

```powershell
python -m asa_ops install asa-local
python -m asa_ops doctor asa-local
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
```

Expected:

- `install` downloads or updates ASA server files through SteamCMD.
- `doctor` reports the ASA binary exists.
- `generate` writes `.generated\asa-local\start.ps1`.
- `start` launches the ASA process.
- `status` reports the tracked process is running.
- `logs` finds the expected ASA log directory and log file.

Actual:

- SteamCMD was installed locally at `C:\steamcmd\steamcmd.exe`.
- `install` created or reused `C:\asa-server`.
- SteamCMD failed to install app `2430930` with `Missing configuration`.
- `doctor` still reports the ASA server binary is missing.
- `generate` wrote `.generated\asa-local\start.ps1`.
- `start` failed during preflight before launching because the binary is missing.
- `status` reports no tracked process.
- `logs` reports the ASA log directory is missing.

Important output:

```text
[install] profile=asa-local -> steamcmd failed
Steam Console Client (c) Valve Corporation - version 1778007485
Loading Steam API...OK
Connecting anonymously to Steam Public...OK
Waiting for client config...OK
Waiting for user info...OK
ERROR! Failed to install app '2430930' (Missing configuration)
```

```text
[doctor] profile=asa-local
[ok] profile loaded
[ok] runtime.install_dir configured: C:\asa-server
[fail] missing binary: C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
[ok] generated start script exists: .generated\asa-local\start.ps1
```

```text
[generate] profile=asa-local -> wrote .generated\asa-local\start.ps1
```

```text
[start] profile=asa-local -> preflight failed
missing binary:
C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe

suggested fix:
set runtime.install_dir in server_profiles/asa-local.yaml to the real ASA install directory
```

```text
[status] profile=asa-local -> no process tracked
```

```text
[logs] profile=asa-local -> log directory not found
expected:
C:\asa-server\ShooterGame\Saved\Logs
```

Result:

FAIL

## Run #3

Goal:

Verify SteamCMD metadata and retry ASA install after the first `Missing configuration` failure.

Commands:

```powershell
C:\steamcmd\steamcmd.exe +login anonymous +app_info_update 1 +app_info_print 2430930 +quit
C:\steamcmd\steamcmd.exe +force_install_dir C:\asa-server +login anonymous +app_update 2430930 validate +quit
python -m asa_ops doctor asa-local
```

Expected:

- SteamCMD can print app metadata for `2430930`.
- A clean `app_update 2430930 validate` retry succeeds.
- `doctor` finds `ArkAscendedServer.exe`.

Actual:

- `app_info_print 2430930` exited with code `0`.
- Steam app metadata identifies `2430930` as `ARK: Survival Ascended Dedicated Server`.
- Steam app metadata lists the Windows executable as `\ShooterGame\Binaries\Win64\ArkAscendedServer.exe`.
- The clean `app_update 2430930 validate` retry exited with code `0`.
- SteamCMD printed `Success! App '2430930' fully installed.`
- `doctor` found the expected ASA server binary.

Important output:

```text
AppID : 2430930
"name"        "ARK: Survival Ascended Dedicated Server"
"executable"        "\ShooterGame\Binaries\Win64\ArkAscendedServer.exe"
```

```text
Success! App '2430930' fully installed.
```

```text
[doctor] profile=asa-local
[ok] profile loaded
[ok] runtime.install_dir configured: C:\asa-server
[ok] binary found: C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
[ok] generated start script exists: .generated\asa-local\start.ps1
```

Result:

SUCCESS

## Run #6

Goal:

Full clean restart cycle.

Steps:

```powershell
python -m asa_ops stop asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
```

Expected:

- `stop` stops the currently tracked ASA process.
- `start` launches ASA again and returns promptly.
- `status` reports the newly tracked process as running.
- `logs` shows the expected ASA startup lines.

Actual:

- `stop` stopped process `26472`.
- `start` launched process `23232` and returned promptly.
- `process.json` contains PID `23232`.
- `status` reports process `23232` is running.
- `logs` show BattlEye startup, full server name, and Steam subsystem success.

Important output:

```text
[stop] profile=asa-local -> stopped process 26472
[start] profile=asa-local -> launching process
Started ASA server process 23232
[status] profile=asa-local -> running (pid=23232)
```

```json
{
  "pid": 23232
}
```

```text
[2026.05.05-22.49.29:856][  3]BattlEye successfully started.
[2026.05.05-22.49.30:884][  3]Server: "My ASA Test Server" has successfully started!
[2026.05.05-22.49.30:891][  3]Steam Subsystem initialized: Success
```

Verdict:

SUCCESS

## Run #9 - Timeline

Goal:

Verify timeline shows emitted events.

Steps:

```powershell
python -m asa_ops start asa-local
python -m asa_ops health asa-local
python -m asa_ops timeline asa-local
python -m asa_ops stop asa-local
```

Expected:

```text
[timeline] profile=asa-local
<timestamp> server_ready
```

Actual:

- `start` launched process `5448`.
- `health` returned `READY` and emitted a `server_ready` event.
- `timeline` printed the emitted event.
- `stop` stopped process `5448`.

Important output:

```text
[start] profile=asa-local -> launching process
Started ASA server process 5448
[health] profile=asa-local -> READY
[timeline] profile=asa-local
2026-05-05T23:21:45.195788+00:00 server_ready
[stop] profile=asa-local -> stopped process 5448
```

Verdict:

SUCCESS

## Run #10 - Semantic config presets

Goal:

Verify deterministic preset merge and config generation.

Commands:

```powershell
python -m asa_ops config asa-local
type .generated\asa-local\GameUserSettings.ini
python -m unittest
```

Expected:

`mid_rate` + `high_xp` generates:

```text
XPMultiplier=5
HarvestAmountMultiplier=3
TamingSpeedMultiplier=5
```

Actual:

```text
[config] profile=asa-local -> wrote GameUserSettings.ini
XPMultiplier=5
HarvestAmountMultiplier=3
TamingSpeedMultiplier=5
```

```text
Ran 33 tests in 0.147s

OK
```

Verdict:

SUCCESS

## Run #11 - Plan Runner

Goal:

Execute deterministic ASA smoke plan:

doctor -> generate -> config -> start -> health -> timeline -> stop

Expected:

- plan loads
- steps execute in order
- health reaches READY
- timeline shows server_started, server_ready, server_stopped
- plan completes

Actual:

```text
[plan] loaded plans/asa-smoke.json
[plan] profile=asa-local
[step 1/7] doctor
[doctor] profile=asa-local
[ok] profile loaded
[ok] runtime.install_dir configured: C:\asa-server
[ok] binary found: C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
[ok] generated start script exists: .generated\asa-local\start.ps1
[step 2/7] generate
[generate] profile=asa-local -> wrote .generated\asa-local\start.ps1
[step 3/7] config
[config] profile=asa-local -> wrote GameUserSettings.ini
[step 4/7] start
[start] profile=asa-local -> launching process
Started ASA server process 15536
[step 5/7] health
[health] profile=asa-local -> READY
[step 6/7] timeline
[timeline] profile=asa-local
2026-05-06T08:40:59.121818+00:00 server_started
2026-05-06T08:40:59.124659+00:00 server_ready
[step 7/7] stop
[stop] profile=asa-local -> stopped process 15536
[plan] completed
```

Post-run timeline:

```text
[timeline] profile=asa-local
2026-05-06T08:40:59.121818+00:00 server_started
2026-05-06T08:40:59.124659+00:00 server_ready
2026-05-06T08:40:59.457378+00:00 server_stopped
```

Tests:

```text
Ran 38 tests in 0.152s

OK
```

Verdict:

SUCCESS

## Run #13 - Adaptive Decision Points

Goal:

Verify health READY allows plan continuation and result artifact includes timing fields.

Commands:

```powershell
python -m asa_ops run-plan plans/asa-smoke.json
python -m unittest
dir .generated\asa-local\plan-runs
type .generated\asa-local\plan-runs\2026-05-06T09-53-19.895033Z.json
```

Actual:

```text
[plan] loaded plans/asa-smoke.json
[plan] profile=asa-local
[step 1/7] doctor
[doctor] profile=asa-local
[ok] profile loaded
[ok] runtime.install_dir configured: C:\asa-server
[ok] binary found: C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
[ok] generated start script exists: .generated\asa-local\start.ps1
[step 2/7] generate
[generate] profile=asa-local -> wrote .generated\asa-local\start.ps1
[step 3/7] config
[config] profile=asa-local -> wrote GameUserSettings.ini
[step 4/7] start
[start] profile=asa-local -> launching process
Started ASA server process 23416
[step 5/7] health
[health] profile=asa-local -> READY
[step 6/7] timeline
[timeline] profile=asa-local
2026-05-06T08:40:59.121818+00:00 server_started
2026-05-06T08:40:59.124659+00:00 server_ready
2026-05-06T08:40:59.457378+00:00 server_stopped
2026-05-06T09:00:17.743763+00:00 server_started
2026-05-06T09:00:17.746460+00:00 server_ready
2026-05-06T09:00:18.089331+00:00 server_stopped
2026-05-06T09:53:20.654139+00:00 server_started
2026-05-06T09:53:20.656965+00:00 server_ready
[step 7/7] stop
[stop] profile=asa-local -> stopped process 23416
[plan] completed
```

Tests:

```text
Ran 44 tests in 0.198s

OK
```

Result artifact:

```json
{
  "plan": "plans/asa-smoke.json",
  "profile": "asa-local",
  "status": "completed",
  "started_at": "2026-05-06T09:53:19.895033Z",
  "completed_at": "2026-05-06T09:53:21.005026Z",
  "duration_seconds": 1.11,
  "steps": [
    {
      "name": "doctor",
      "status": "ok"
    },
    {
      "name": "generate",
      "status": "ok"
    },
    {
      "name": "config",
      "status": "ok"
    },
    {
      "name": "start",
      "status": "ok"
    },
    {
      "name": "health",
      "status": "ok"
    },
    {
      "name": "timeline",
      "status": "ok"
    },
    {
      "name": "stop",
      "status": "ok"
    }
  ]
}
```

Verdict:

SUCCESS

## Run #14 - Failure Plan Proof

Goal:

Prove that the deterministic plan runner stops safely when a health decision fails.

Commands:

```powershell
python -m asa_ops stop asa-local
python -m asa_ops run-plan plans/asa-health-fail.json
dir .generated\asa-local\plan-runs
type .generated\asa-local\plan-runs\2026-05-06T10-12-27.071240Z.json
python -m unittest
```

Actual:

```text
[stop] profile=asa-local -> no running process found
```

```text
[plan] loaded plans/asa-health-fail.json
[plan] profile=asa-local
[step 1/2] health
[health] profile=asa-local -> READY
[plan] failed at step 1: health
```

Result artifact:

```json
{
  "plan": "plans/asa-health-fail.json",
  "profile": "asa-local",
  "status": "failed",
  "started_at": "2026-05-06T10:12:27.071240Z",
  "completed_at": "2026-05-06T10:12:27.072762Z",
  "duration_seconds": 0.002,
  "failed_step": "health",
  "reason": "health_not_ready",
  "steps": [
    {
      "name": "health",
      "status": "failed"
    }
  ]
}
```

Tests:

```text
Ran 46 tests in 0.216s

OK
```

Verdict:

SUCCESS

## Run #8 - Event emission

Goal:

`health` READY appends `server_ready` event.

Steps:

```powershell
python -m asa_ops start asa-local
python -m asa_ops health asa-local
type .generated\asa-local\events.jsonl
python -m asa_ops stop asa-local
```

Expected:

READY + one JSONL event.

Actual:

- `start` launched process `24808`.
- `health` returned `READY`.
- `.generated\asa-local\events.jsonl` contained one `server_ready` event for `asa-local`.
- `stop` stopped process `24808`.

Important output:

```text
[start] profile=asa-local -> launching process
Started ASA server process 24808
[health] profile=asa-local -> READY
[stop] profile=asa-local -> stopped process 24808
```

```json
{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-05T23:10:33.595552+00:00"}
```

Verdict:

SUCCESS

## Run #7 - Health Detection

Goal:

Validate minimal health detection after a real ASA start.

Steps:

```powershell
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops health asa-local
python -m asa_ops logs asa-local
python -m asa_ops stop asa-local
```

Expected:

- `start` launches ASA and returns promptly.
- `status` reports the tracked process as running.
- `health` reports `READY` after startup log signals appear.
- `logs` show the startup signals used by `health`.
- `stop` stops the tracked process.

Actual:

- `start` launched process `21644`.
- `status` reported process `21644` as running.
- `health` reported `READY`.
- `logs` included BattlEye success, server started, and Steam subsystem success.
- `stop` stopped process `21644`.

Important output:

```text
[start] profile=asa-local -> launching process
Started ASA server process 21644
[status] profile=asa-local -> running (pid=21644)
[health] profile=asa-local -> READY
[stop] profile=asa-local -> stopped process 21644
```

Health signals:

```text
[2026.05.05-23.03.08:376][  3]BattlEye successfully started.
[2026.05.05-23.03.09:400][  3]Server: "My ASA Test Server" has successfully started!
[2026.05.05-23.03.09:407][  3]Steam Subsystem initialized: Success
```

Verdict:

SUCCESS

## Run #4

Goal:

Start real ASA server through generated `start.ps1`.

Commands:

```powershell
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
```

Expected:

- `generate` writes `.generated\asa-local\start.ps1`.
- `start` launches the ASA process.
- `status` reports the tracked process is running.
- `logs` finds `ShooterGame\Saved\Logs\ShooterGame.log`.

Actual:

- `generate` wrote `.generated\asa-local\start.ps1`.
- `start` did launch `ArkAscendedServer.exe`, but the CLI command did not return before the 124 second command timeout.
- `.generated\asa-local\process.json` was created with PID `20644`.
- `status` reports the tracked process is running.
- `ShooterGame\Saved\Logs` exists.
- `ShooterGame.log` exists.
- Logs show BattlEye started successfully.
- Logs show Steam subsystem initialized successfully.
- Logs show full startup completed in `41.06 seconds`.
- No port, admin password, missing runtime, or BattlEye crash was observed in the captured log output.

Important output:

```text
[generate] profile=asa-local -> wrote .generated\asa-local\start.ps1
```

```text
command timed out after 124065 milliseconds
```

```json
{
  "pid": 20644
}
```

```text
[status] profile=asa-local -> running (pid=20644)
```

```text
[logs] profile=asa-local -> showing last 80 lines
[2026.05.05-22.37.20:502][  8]Server Initializing with BattlEye Anti-Cheat Protection. If you do not wish to use BattlEye, please launch with -NoBattlEye
[2026.05.05-22.37.20:509][  8]BattlEye successfully started.
[2026.05.05-22.37.21:533][  8]Server: "My" has successfully started!
[2026.05.05-22.37.21:541][  8]Steam Subsystem initialized: Success
[2026.05.05-22.37.54:407][  8]Commandline:  TheIsland_WP?SessionName=My ASA Test Server?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015
[2026.05.05-22.37.54:407][  8]Full Startup: 41.06 seconds
```

Notes:

- The process is alive, but the `start` CLI behavior is not clean yet because the command timed out instead of returning promptly.
- The log line `Server: "My" has successfully started!` may indicate the unquoted spaced server name is being interpreted only up to the first word. This needs verification before changing launch arguments.

Result:

PARTIAL

## Run #5

Goal:

Verify start timeout fix and quoted `SessionName` fix.

Commands:

```powershell
python -m asa_ops stop asa-local
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
```

Expected:

- `stop` stops the previous tracked process.
- `generate` writes an updated `start.ps1`.
- `start` returns promptly after launching ASA.
- `status` reports the tracked process is running.
- `logs` show the full server name with spaces.

Actual:

- Previous process `15628` was stopped.
- `generate` wrote `.generated\asa-local\start.ps1`.
- `start` returned promptly and started process `26472`.
- `status` reports process `26472` is running.
- `logs` show BattlEye and Steam subsystem startup.
- `logs` show the full server name: `My ASA Test Server`.

Important output:

```text
[stop] profile=asa-local -> stopped process 15628
[generate] profile=asa-local -> wrote .generated\asa-local\start.ps1
[start] profile=asa-local -> launching process
Started ASA server process 26472
[status] profile=asa-local -> running (pid=26472)
```

```text
[2026.05.05-22.43.38:892][  5]Server: "My ASA Test Server" has successfully started!
[2026.05.05-22.43.38:895][  5]Steam Subsystem initialized: Success
```

Generated start script:

```powershell
$arguments = 'TheIsland_WP?SessionName="My ASA Test Server"?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015'
$process = Start-Process -FilePath '.\ArkAscendedServer.exe' -ArgumentList $arguments -PassThru -WindowStyle Hidden
```

Result:

SUCCESS
