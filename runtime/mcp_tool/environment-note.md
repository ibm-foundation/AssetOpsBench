## Working environment

You have a terminal in an offline Linux container. The task's data and actions are provided by MCP
servers. The `mcp-tool` command reaches them:

    mcp-tool list                          # every tool, one line each; can be piped to grep
    mcp-tool describe SERVER               # what a server says about itself, if anything
    mcp-tool describe SERVER TOOL          # full description and input schema
    mcp-tool call SERVER TOOL '{"key": "value"}'
    mcp-tool call SERVER TOOL @args.json   # arguments from a file, or - for standard input

`call` prints the tool's complete result as JSON. Terminal output may be cut when it is long, so
save large results to a file (`mcp-tool call ... > /tmp/result.json`) and read them from there.
`call` waits a limited time for an answer; `--timeout SECONDS` changes the limit.
`mcp-tool --help` explains the time limits and exit codes.
