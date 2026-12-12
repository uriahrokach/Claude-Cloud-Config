# Workstation files

These are the only files a workstation needs. They stay the same when the defaults change.

| File | Linux / WSL | Windows |
|---|---|---|
| Helper | `/usr/bin/ccfg-policy` | `C:\Program Files\ccfg\ccfg-policy.exe` |
| Server address (`config.toml`) | `/etc/ccfg/config.toml` | `C:\ProgramData\ccfg\config.toml` |
| Points Claude Code at the helper (`managed-settings.json`) | `/etc/claude-code/managed-settings.json` | `C:\Program Files\ClaudeCode\managed-settings.json` |

Install the helper before `managed-settings.json`: Claude Code refuses to start if
`policyHelper.path` does not exist. With APT, make the `claude-code` package depend on a `ccfg`
package that ships all three files.

- **Helper build:** it has no dependencies outside the Python standard library (3.12+). Ship it
  as a PyInstaller build, or as a venv under `/opt/ccfg` with a symlink in `/usr/bin`. Windows
  needs an `.exe`.
- **WSL:** each distro is a separate Linux system. Install the package inside the distro.
