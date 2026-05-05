# Failure Cases

## Missing ASA Install Path

Observed in Run #1.

Profile:

```yaml
runtime:
  type: local_windows
  install_dir: C:\asa-server
```

Failure:

```text
[start] profile=asa-local -> preflight failed
missing binary:
C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe

suggested fix:
set runtime.install_dir in server_profiles/asa-local.yaml to the real ASA install directory
```

Meaning:

The generated script is deterministic and points at the expected ASA server binary, but the configured install path does not exist on this machine or does not contain the ASA server executable.

Next check:

Point `runtime.install_dir` at the real ASA server install directory, then rerun:

```powershell
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
```

Doctor output:

```text
[doctor] profile=asa-local
[ok] profile loaded
[ok] runtime.install_dir configured: C:\asa-server
[fail] missing binary: C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
```

## SteamCMD app_update 2430930 fails with Missing configuration

Observed in Run #2.

Command attempted:

```powershell
C:\steamcmd\steamcmd.exe +force_install_dir C:\asa-server +login anonymous +app_update 2430930 validate +quit
```

Expected result:

SteamCMD downloads or updates the ASA server files and creates:

```text
C:\asa-server\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
```

Actual error:

```text
ERROR! Failed to install app '2430930' (Missing configuration)
```

Current hypotheses:

1. Anonymous login may not be enough for this ASA app/config.
2. SteamCMD app metadata/config may require a different login/session.
3. App id or branch/config needs verification.
4. SteamCMD may need a clean retry after self-update. This matched the next observed install run: the same `app_update 2430930 validate` command succeeded after SteamCMD had updated itself.

Do not bypass this by pretending installation succeeded. The binary must exist before start.

## Start command times out while ASA process keeps running

Observed in Run #4.

Command attempted:

```powershell
python -m asa_ops start asa-local
```

Expected result:

The CLI launches ASA, records the PID in `.generated\asa-local\process.json`, prints the start result, and returns promptly.

Actual result:

```text
command timed out after 124065 milliseconds
```

Follow-up checks showed:

```text
[status] profile=asa-local -> running (pid=20644)
```

```text
[2026.05.05-22.37.21:533][  8]Server: "My" has successfully started!
[2026.05.05-22.37.21:541][  8]Steam Subsystem initialized: Success
[2026.05.05-22.37.54:407][  8]Full Startup: 41.06 seconds
```

Meaning:

The generated start script can launch ASA and record the PID, but the CLI start command may not return cleanly while the child server process continues running.

Current hypotheses:

1. PowerShell `Start-Process` with redirected server output may be waiting on redirected handles.
2. The Python subprocess may be waiting for the PowerShell process even though ASA has already launched.
3. The generated script may need a more detached launch pattern.

Do not treat this as a failed ASA launch. Verify with `status` and `logs` before changing start behavior.

Fix note:

The generated `start.ps1` no longer redirects server stdout/stderr through `Start-Process`. It launches with `-PassThru -WindowStyle Hidden`, writes `process.json`, and returns promptly.

Verified after fix:

```text
[start] profile=asa-local -> launching process
Started ASA server process 26472
[status] profile=asa-local -> running (pid=26472)
```

## Server name with spaces may be truncated

Observed in Run #4.

Configured profile value:

```yaml
server_name: My ASA Test Server
```

Logged startup line:

```text
[2026.05.05-22.37.21:533][  8]Server: "My" has successfully started!
```

Logged command line:

```text
TheIsland_WP?SessionName=My ASA Test Server?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015
```

Current hypothesis:

The spaced `SessionName` may need quoting or URL encoding in the generated launch arguments.

Do not change launch argument encoding until this is verified against ASA behavior.

Fix note:

The generated launch argument now quotes the `SessionName` value:

```powershell
TheIsland_WP?SessionName="My ASA Test Server"?MaxPlayers=10?ServerAdminPassword=changeme -port=7777 -QueryPort=27015
```

Verified after fix:

```text
[2026.05.05-22.43.38:892][  5]Server: "My ASA Test Server" has successfully started!
```
