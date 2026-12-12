# Client bootstrap

These are the only files a workstation needs. They never change when policy changes:
`ccfg-policy` fetches the policy from the config service every time Claude Code asks.

| File | Linux / WSL | Windows |
|---|---|---|
| Bootstrap policy (`managed-settings.json`) | `/etc/claude-code/managed-settings.json` | `C:\Program Files\ClaudeCode\managed-settings.json` |
| Server address (`config.toml`) | `/etc/ccfg/config.toml` | `C:\ProgramData\ccfg\config.toml` |
| Helper binaries | `/usr/bin/ccfg`, `/usr/bin/ccfg-policy` | `C:\Program Files\ccfg\ccfg.exe`, `ccfg-policy.exe` |

## Internal APT package

Make the internal `claude-code` package depend on a `ccfg` package that ships:

1. the `ccfg` and `ccfg-policy` executables (a PyInstaller build, or a venv under `/opt/ccfg`
   with symlinks in `/usr/bin`),
2. `/etc/ccfg/config.toml`, marked as a conffile,
3. `/etc/claude-code/managed-settings.json`, from this folder.

The dependency means the helper is always installed before the file that points at it.
That matters because Claude Code refuses to start if `policyHelper.path` does not exist.

## WSL

Each WSL distro is a separate Linux system. Install the same package inside the distro.

## Windows

`policyHelper.path` must be an absolute path to an `.exe`. Ship the PyInstaller build with
an MSI/winget package or Intune, and write both files above.
