# Генерируемые артефакты

В MSLX Tools есть два разных типа генерируемых данных. Их важно не смешивать: обычная установка подготавливает сервер, а данные конкретной базы Mobile SMARTS создаются отдельно, потому что зависят от папки `Document` пользователя.

## Что MCP-сервер использует напрямую

| Возможность | Нужные генерируемые данные | Где находится |
|---|---|---|
| `validate_mslx_syntax` | `MobileSmartsSyntaxChecker.exe` | `MobileSmartsSyntaxChecker/bin/` |
| `save_sdd_doc` | заранее ничего не нужно | создает `Document/Docs/<name>.md` |
| `semantic_search_syntax` | коллекция Qdrant `mobilesmarts_knowledge` | Qdrant по адресу `http://localhost:6333` |
| Проверка синтаксиса агентом | `_Syntax_Dictionary.md` для целевой базы | рекомендуется: `Document/Docs/_Syntax_Dictionary.md` |
| Веб-интерфейс RAG | `Cleaned_Markdown` и официальная документация | `Document/Cleaned_Markdown`, `Vector_dev/Official_Docs` |

MCP-сервер не читает `docs/reference/_Syntax_Dictionary.md` напрямую. Это встроенный справочник для людей и агентов. Для реальной клиентской базы генерируйте словарь из ее папки `Document` и сохраняйте его в `Document/Docs/` этой базы.

## Обычная установка

`setup.bat minimal` и обычный `setup.bat` устанавливают сервер, зависимости, `.env` и сборщик синтаксиса. Они не создают RAG-артефакты конкретной клиентской базы. Если путь к базе уже известен и артефакты нужно создать во время установки, используйте:

```powershell
.\setup.bat with-db "C:\Cleverence\Databases\MyBase\Document"
```

Причина: генерации нужен конкретный путь к базе Mobile SMARTS, а индексация Qdrant требует embeddings через OpenRouter или локальную Ollama.

## Подготовка клиентской базы

Запуск напрямую:

```powershell
.\prepare_rag.bat "C:\Cleverence\Databases\MyBase\Document"
```

Или запуск как часть установки:

```powershell
.\setup.bat with-db "C:\Cleverence\Databases\MyBase\Document"
```

Обе команды требуют существующую папку `Document`. Они создают:

```text
C:\Cleverence\Databases\MyBase\Document\Cleaned_Markdown\
C:\Cleverence\Databases\MyBase\Document\Docs\_Syntax_Dictionary.md
```

`Cleaned_Markdown` используется как исходный материал для индексации Qdrant. `_Syntax_Dictionary.md` используется агентом перед записью выражений Mobile SMARTS.

## Заполнение Qdrant для `semantic_search_syntax`

1. Запустите Qdrant:
   ```powershell
   docker compose up -d
   ```
2. Запустите веб-интерфейс RAG:
   ```powershell
   .\.venv\Scripts\python.exe Vector_dev\web_rag.py
   ```
3. В интерфейсе укажите:
   - папка с кодом: `C:\Cleverence\Databases\MyBase\Document\Cleaned_Markdown`
   - папка официальной документации: `<repo>\Vector_dev\Official_Docs`
4. Нажмите `Индексировать базу`.

После этого MCP-инструмент `semantic_search_syntax` сможет искать по коллекции `mobilesmarts_knowledge`.

## Быстрая проверка

- `check.bat` проверяет установку и доступность Qdrant.
- `tests/test_search.py` проверяет поиск Qdrant после индексации.
- `tests/test_hybrid.py` дополнительно требует `MSLX_RAG_TEST_DIR` или локальную папку `Cleaned_Markdown`.
