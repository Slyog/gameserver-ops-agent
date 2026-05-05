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
