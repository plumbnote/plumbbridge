---
title: OpenCode
---

# OpenCode

```sh
plumbbridge config openapi.json --base-url https://api.example.com --client opencode
```

prints an `opencode mcp add NAME -- <python> -m plumbbridge serve ...` command. Run it yourself.

## Credentials

OpenCode's `mcp add` takes no environment values. With `--header-env`, PlumbBridge says so on stderr,
and you set the variable by hand in `opencode.json` (`~/.config/opencode/opencode.json`, or the
project's) under `environment`:

```json
{
  "mcp": {
    "warehouse": {
      "type": "local",
      "command": ["/path/to/python", "-m", "plumbbridge", "serve", "/path/to/warehouse.json",
                  "--base-url", "https://warehouse.example.com",
                  "--header-env", "Authorization=WAREHOUSE_AUTH"],
      "environment": { "WAREHOUSE_AUTH": "Bearer <your token>" }
    }
  }
}
```

Use the Python path and arguments from the printed command. Restart OpenCode afterwards.
