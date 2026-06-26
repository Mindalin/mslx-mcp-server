# Phoenix / OpenTelemetry Observability

MSLX Tools can trace MCP tool calls to Phoenix through OpenTelemetry. Tracing is optional and disabled by default for safer end-user deployment.

## Environment

```env
MSLX_PHOENIX_TRACING_ENABLED=false
MSLX_PHOENIX_GRPC_ENDPOINT=http://127.0.0.1:4317
MSLX_PHOENIX_GRPC_INSECURE=true
MSLX_PHOENIX_CAPTURE_TOOL_PAYLOADS=false
PHOENIX_PROJECT_NAME=mslx-mcp-server
OTEL_SERVICE_NAME=mslx-mcp-server
```

Keep `MSLX_PHOENIX_CAPTURE_TOOL_PAYLOADS=false` unless you are debugging locally and understand that tool arguments/results can contain business data, file paths, endpoint URLs, BSL code, or credentials-like values. The server redacts common secret keys, but disabling payload capture is the safer default.

## Expected Local Phoenix Setup

- UI: `http://127.0.0.1:6006`
- OTLP gRPC: `http://127.0.0.1:4317`
- Project: `mslx-mcp-server`

## Smoke Test

1. Start Phoenix and the MSLX MCP server.
2. Set `MSLX_PHOENIX_TRACING_ENABLED=true` in `.env`.
3. Keep payload capture disabled for the first test.
4. Restart the MCP client/Codex session.
5. Call a harmless tool, for example `validate_mslx_syntax` with `source="1+1"`.
6. Confirm Phoenix shows new traces for project `mslx-mcp-server`.

If traces do not appear, the most common cause is that the MCP server process was not restarted after changing `.env`.

## What To Inspect

- Slow tools and repeated failures.
- Edit tools called before SDD approval.
- Missing reachability or `find_usages` before global-operation edits.
- Large payload traces that should remain disabled or redacted.