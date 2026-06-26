# Generated Artifacts

MSLX Tools has two different kinds of generated data. They are not the same thing, and they are not generated automatically during a normal install because they depend on the user's concrete Mobile SMARTS database.

## What The MCP Server Uses Directly

| Feature | Required generated data | Where it lives |
|---|---|---|
| `validate_mslx_syntax` | `MobileSmartsSyntaxChecker.exe` | `MobileSmartsSyntaxChecker/bin/` |
| `save_sdd_doc` | none before use | creates `Document/Docs/<name>.md` |
| `semantic_search_syntax` | Qdrant collection `mobilesmarts_knowledge` | Qdrant at `http://localhost:6333` |
| Agent syntax discipline | `_Syntax_Dictionary.md` for the target database | recommended: `Document/Docs/_Syntax_Dictionary.md` |
| RAG web UI | `Cleaned_Markdown` and official docs | `Document/Cleaned_Markdown`, `Vector_dev/Official_Docs` |

The MCP server does not read `docs/reference/_Syntax_Dictionary.md` directly. That file is a bundled reference for humans/agents. For real work, generate a dictionary from the target customer's `Document` folder and store it in that database's `Document/Docs/` folder.

## Normal Install

`setup.bat minimal` and `setup.bat` install the server, dependencies, `.env`, and syntax checker. They do not generate customer-specific RAG artifacts. Use `setup.bat with-db "C:\Cleverence\Databases\MyBase\Document"` when the database path is known and artifacts should be generated during install.

Reason: generation requires a concrete Mobile SMARTS database path, and Qdrant indexing requires embeddings through OpenRouter or local Ollama.

## Prepare A Customer Database

Run:

```powershell
.\prepare_rag.bat "C:\Cleverence\Databases\MyBase\Document"
```

Or run it as part of installation:

```powershell
.\setup.bat with-db "C:\Cleverence\Databases\MyBase\Document"
```

Both commands require an existing `Document` folder. They create:

```text
C:\Cleverence\Databases\MyBase\Document\Cleaned_Markdown\
C:\Cleverence\Databases\MyBase\Document\Docs\_Syntax_Dictionary.md
```

`Cleaned_Markdown` is used as source material for Qdrant indexing. `_Syntax_Dictionary.md` is used by the agent workflow before writing Mobile SMARTS expressions.

## Populate Qdrant For `semantic_search_syntax`

1. Start Qdrant:
   ```powershell
   docker compose up -d
   ```
2. Start the RAG UI:
   ```powershell
   .\.venv\Scripts\python.exe Vector_dev\web_rag.py
   ```
3. In the UI, set:
   - code folder: `C:\Cleverence\Databases\MyBase\Document\Cleaned_Markdown`
   - official docs folder: `<repo>\Vector_dev\Official_Docs`
4. Click `Индексировать базу`.

After this, MCP tool `semantic_search_syntax` can search collection `mobilesmarts_knowledge`.

## Quick Verification

- `check.bat` verifies installation and Qdrant availability.
- `tests/test_search.py` verifies Qdrant search after indexing.
- `tests/test_hybrid.py` also needs `MSLX_RAG_TEST_DIR` or a local `Cleaned_Markdown` folder.
