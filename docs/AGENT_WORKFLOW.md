# Agent Workflow For MSLX Tools

This document is the portable version of the local Codex workflow used with MSLX Tools. It is intended for end users who will run the MCP server from Codex and want the same safety gates.

## 1. SDD Gate

Before any `.mslx`, document mapping, Cleverence business-process, EPF/CFE, or 1C integration edit:

1. Collect context with MCP tools using absolute paths.
2. Save an SDD under `Document/Docs/` with `save_sdd_doc`.
3. Stop and ask:
   `SDD сохранен/обновлен. Прочитайте его. Утверждаете SDD для реализации? Ответьте "Утверждаю SDD" для продолжения.`
4. Continue only after the user explicitly answers `Утверждаю SDD`.

If the requirement changes after approval, update the SDD and repeat the gate.

## 2. Required Context Collection

Use this sequence for Mobile SMARTS changes:

1. `trace_document_entrypoint`
2. `trace_operation_calls`
3. `find_reachable_actions` or `explain_call_path_to_action`
4. `get_deep_operation_context`
5. `list_variables`
6. `read_global_fields`
7. `find_usages` for global operations
8. `semantic_search_syntax` when syntax or methods are not already confirmed by the local dictionary

Never select an operation by name alone. If a PRD names an operation that is not reachable from the actual document entrypoint, record the mismatch in the SDD and design against the reachable path.

## 3. Safe Edit Gate

After SDD approval:

1. Run `git status --short`.
2. Identify only files relevant to the request.
3. Re-run reachability if document type, operation, action, or field names changed.
4. Validate every expression/template/code block before writing it.
5. Apply the smallest coherent MCP edit.
6. Re-read the changed operation/action with MCP.
7. Re-run validation and call-path checks when control flow changed.

Use only MCP edit tools for `.mslx`/document XML changes:

- `copy_operation_file`
- `update_action_code`
- `update_in_values`
- `update_node_attributes`
- `add_action_node`
- `delete_action_node`
- `update_operation_action_io`
- `update_comparing_field_names_for_current_items`
- `add_document_type_column`
- `update_operation_root_attributes`

## 4. Review Gate

After local edits:

1. Run `git diff` for changed files.
2. Summarize changed files, validations, and residual risks.
3. Ask exactly:
   `Изменения внесены локально. Вы утверждаете этот diff? Ответьте "Да" для коммита или "Нет" для отката (git restore).`
4. Stop.

Commit or rollback only after the user's answer.

## 5. Codex Setup Checklist

For a new Codex user:

1. Run `setup.bat` or `setup.bat minimal`.
2. Run `check.bat`.
3. Copy `examples/codex-config.toml` into the user's Codex config and adjust paths if needed.
4. Restart Codex so it picks up `AGENTS.md` and the MCP server config.
5. Ask Codex to call a read-only tool first, for example `validate_mslx_syntax` with `1+1`.