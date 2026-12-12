# Client test workstation

A throwaway container with real Claude Code and `ccfg` installed the way the OS package
installs them. Use it to check that Claude Code applies what `ccfg-policy` returns.

Start the stack first (`docker compose -f deploy/compose.yaml up -d --build`). Then:

```bash
docker build -t ccfg-client-test -f deploy/client-test/Dockerfile .
```

```bash
docker run --rm -it --network host -e ANTHROPIC_API_KEY=sk-ant-test-0000000000000000000000000000 ccfg-client-test claude --debug-file /tmp/claude-debug.log
```

What to look for:

- **Startup screen:** the company announcement. When Claude Code has other notices to show,
  it may sit under "N more notices hidden", and ctrl+o expands it.
- **Logged out:** a visible line `SessionStart:startup says: You are not logged in - ...`
  from the managed hook. Logged-in sessions don't show it.
- **Debug log:** `policyHelper stderr: ccfg: policy source=...` and
  `Replacing all deny rules for destination 'policySettings'`.

The fake key only gets the UI past login, and no model calls are made. Because it points at
Anthropic directly, Claude Code also warns that remote managed settings failed to load and
switches to Manual permission mode. Both are side effects of the test setup.
