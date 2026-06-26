@echo off
chcp 65001 >nul
setlocal

set DOCUMENT_ROOT=%~1
if "%DOCUMENT_ROOT%"=="" (
    if not "%MSLX_DOCUMENT_ROOT%"=="" set DOCUMENT_ROOT=%MSLX_DOCUMENT_ROOT%
)

if "%DOCUMENT_ROOT%"=="" (
    echo Использование: prepare_rag.bat C:\Path\To\Cleverence\Database\Document
    echo Или задайте MSLX_DOCUMENT_ROOT в окружении.
    exit /b 1
)

if not exist "%DOCUMENT_ROOT%" (
    echo ОШИБКА: папка Document не найдена: %DOCUMENT_ROOT%
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo ОШИБКА: виртуальное окружение .venv не найдено. Сначала выполните setup.bat.
    exit /b 1
)

echo ========================================================
echo MSLX Tools: подготовка RAG-артефактов
echo ========================================================
echo Папка Document: %DOCUMENT_ROOT%
echo.

echo [1/3] Конвертация .mslx в Cleaned_Markdown...
.venv\Scripts\python.exe Vector_dev\mslx_cleaning_for_RAG.py "%DOCUMENT_ROOT%"
if errorlevel 1 (
    echo ОШИБКА: mslx_cleaning_for_RAG.py завершился с ошибкой.
    exit /b 1
)

set CLEANED_DIR=%DOCUMENT_ROOT%\Cleaned_Markdown
set DOCS_DIR=%DOCUMENT_ROOT%\Docs
set DICTIONARY_FILE=%DOCS_DIR%\_Syntax_Dictionary.md

if not exist "%DOCS_DIR%" mkdir "%DOCS_DIR%"

echo.
echo [2/3] Генерация словаря синтаксиса...
.venv\Scripts\python.exe tools\generate_ms_dictionary.py --folder "%DOCUMENT_ROOT%" --output "%DICTIONARY_FILE%"
if errorlevel 1 (
    echo ОШИБКА: generate_ms_dictionary.py завершился с ошибкой.
    exit /b 1
)

echo.
echo [3/3] Готово.
echo Cleaned Markdown: %CLEANED_DIR%
echo Словарь синтаксиса: %DICTIONARY_FILE%
echo.
echo Следующий необязательный шаг для semantic_search_syntax:
echo 1. Запустите Qdrant: docker compose up -d
echo 2. Выполните: .venv\Scripts\python.exe Vector_dev\web_rag.py
echo 3. В UI укажите папку с кодом: %CLEANED_DIR%
echo 4. Укажите папку официальной документации: %CD%\Vector_dev\Official_Docs
echo 5. Нажмите "Индексировать базу".
echo ========================================================
