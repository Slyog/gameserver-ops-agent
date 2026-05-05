# ASA Setup Notes

## Manual ASA Installation via SteamCMD

For v0 this project can run a configured SteamCMD executable, but it does not download SteamCMD automatically yet.

Requirements:

- 64-bit Windows
- Strong CPU
- At least 16 GB RAM
- At least 20 GB disk per server
- SteamCMD for Windows

Example paths:

- SteamCMD: `D:\steamcmd`
- ASA install directory: `D:\servers\PvP1`

Manual steps:

1. Create the SteamCMD folder.
2. Download and extract SteamCMD for Windows.
3. Create the server install folder.
4. Run SteamCMD.
5. In SteamCMD, run:

```text
force_install_dir D:\servers\PvP1
login anonymous
app_update 2430930 validate
```

6. After install, the expected ASA server binary is:

```text
D:\servers\PvP1\ShooterGame\Binaries\Win64\ArkAscendedServer.exe
```

7. Update `server_profiles/asa-local.yaml`:

```yaml
runtime:
  type: local_windows
  install_dir: D:\servers\PvP1
  steamcmd_path: D:\steamcmd\steamcmd.exe
```

8. Install or update ASA through the configured SteamCMD executable:

```powershell
python -m asa_ops install asa-local
```

9. Verify the profile and local install:

```powershell
python -m asa_ops doctor asa-local
```

10. Generate and start:

```powershell
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
```

Default firewall/router ports:

- UDP 7777 game
- UDP 7778 peer
- UDP 27015 query
- TCP 27020 RCON optional
