@echo off
chcp 65001 >nul
setlocal

set DOCUMENT_ROOT=%~1
if "%DOCUMENT_ROOT%"=="" (
    if not "%MSLX_DOCUMENT_ROOT%"=="" set DOCUMENT_ROOT=%MSLX_DOCUMENT_ROOT%
)

if "%DOCUMENT_ROOT%"=="" (
    echo Usage: prepare_rag.bat C:\Path\To\Cleverence\Database\Document
    echo Or set MSLX_DOCUMENT_ROOT in the environment.
    exit /b 1
)

if not exist "%DOCUMENT_ROOT%" (
    echo ERROR: Document folder not found: %DOCUMENT_ROOT%
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: .venv is missing. Run setup.bat first.
    exit /b 1
)

echo ========================================================
echo MSLX Tools: prepare RAG artifacts
echo ========================================================
echo Document root: %DOCUMENT_ROOT%
echo.

echo [1/3] Converting .mslx files to Cleaned_Markdown...
.venv\Scripts\python.exe Vector_dev\mslx_cleaning_for_RAG.py "%DOCUMENT_ROOT%"
if errorlevel 1 (
    echo ERROR: mslx_cleaning_for_RAG.py failed.
    exit /b 1
)

set CLEANED_DIR=%DOCUMENT_ROOT%\Cleaned_Markdown
set DOCS_DIR=%DOCUMENT_ROOT%\Docs
set DICTIONARY_FILE=%DOCS_DIR%\_Syntax_Dictionary.md

if not exist "%DOCS_DIR%" mkdir "%DOCS_DIR%"

echo.
echo [2/3] Generating syntax dictionary...
.venv\Scripts\python.exe tools\generate_ms_dictionary.py --folder "%DOCUMENT_ROOT%" --output "%DICTIONARY_FILE%"
if errorlevel 1 (
    echo ERROR: generate_ms_dictionary.py failed.
    exit /b 1
)

echo.
echo [3/3] Done.
echo Cleaned Markdown: %CLEANED_DIR%
echo Syntax dictionary: %DICTIONARY_FILE%
echo.
echo Next optional step for semantic_search_syntax:
echo 1. Start Qdrant: docker compose up -d
echo 2. Run: .venv\Scripts\python.exe Vector_dev\web_rag.py
echo 3. In the UI, set code folder to %CLEANED_DIR%
echo 4. Set official docs folder to %CD%\Vector_dev\Official_Docs
echo 5. Click "Индексировать базу".
echo ========================================================