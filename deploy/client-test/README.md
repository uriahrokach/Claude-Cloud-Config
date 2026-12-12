# Client test workstation

A throwaway container with real Claude Code and the helper installed the way the OS package
installs them. Use it to check what Claude Code does with the defaults.

Start the server first (`docker compose -f deploy/compose.yaml up -d --build`). Then:

```bash
docker build -t ccfg-client-test -f deploy/client-test/Dockerfile .
```

```bash
docker run --rm -it --network host -e ANTHROPIC_API_KEY=sk-ant-test-0000000000000000000000000000 ccfg-client-test claude
```

The fake key only gets the UI past login; no model calls succeed. Run `/permissions` and open the
Deny tab to see the company's rules. `/memory` doesn't list the company instructions, although
Claude Code does send them to the model.
