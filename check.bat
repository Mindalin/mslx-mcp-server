@echo off
chcp 65001 >nul
setlocal

set ERRORS=0

echo ========================================================
echo MSLX Tools: environment check
echo ========================================================

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: .venv is missing. Run setup.bat first.
    set ERRORS=1
) else (
    echo OK: Python venv found.
)

if not exist ".env" (
    echo WARNING: .env is missing. Copy .env.example to .env and fill local paths.
) else (
    echo OK: .env found.
)
if exist ".env" for /f "usebackq tokens=1,* delims==" %%A in (".env") do if "%%A"=="MSLX_DOCUMENT_ROOT" set MSLX_DOCUMENT_ROOT=%%B

if exist ".venv\Scripts\python.exe" (
    echo.
    echo [1/5] Python syntax check...
    .venv\Scripts\python.exe -m py_compile server.py cleverence_1c_tools.py tests\test_search.py tests\test_hybrid.py Vector_dev\web_rag.py Vector_dev\Qdrant_vector_ms_build.py Vector_dev\mslx_cleaning_for_RAG.py tools\generate_ms_dictionary.py
    if errorlevel 1 (
        echo ERROR: Python syntax check failed.
        set ERRORS=1
    ) else (
        echo OK: Python syntax check passed.
    )

    echo.
    echo [2/5] Import check...
    .venv\Scripts\python.exe -c "import server; print('OK: server import passed')"
    if errorlevel 1 (
        echo ERROR: server import failed.
        set ERRORS=1
    )
)

echo.
echo [3/5] Syntax checker binary...
if exist "MobileSmartsSyntaxChecker\bin\MobileSmartsSyntaxChecker.exe" (
    echo OK: MobileSmartsSyntaxChecker.exe found.
) else (
    echo WARNING: MobileSmartsSyntaxChecker.exe not found. Run MobileSmartsSyntaxChecker\build.ps1 or setup.bat.
)

echo.
echo [4/5] Qdrant endpoint...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri 'http://localhost:6333/collections'; if ($r.StatusCode -eq 200) { Write-Host 'OK: Qdrant is responding.' } else { Write-Host ('WARNING: Qdrant returned HTTP ' + $r.StatusCode) } } catch { Write-Host 'WARNING: Qdrant is not responding. This is OK for minimal MCP usage without RAG.' }"

echo.
echo [5/5] Generated customer artifacts...
if "%MSLX_DOCUMENT_ROOT%"=="" (
    echo INFO: MSLX_DOCUMENT_ROOT is not set. To prepare a database, run prepare_rag.bat "C:\Path\To\Document".
) else (
    if exist "%MSLX_DOCUMENT_ROOT%\Cleaned_Markdown" (
        echo OK: Cleaned_Markdown found: %MSLX_DOCUMENT_ROOT%\Cleaned_Markdown
    ) else (
        echo INFO: Cleaned_Markdown not found for %MSLX_DOCUMENT_ROOT%. Run prepare_rag.bat "%MSLX_DOCUMENT_ROOT%".
    )
    if exist "%MSLX_DOCUMENT_ROOT%\Docs\_Syntax_Dictionary.md" (
        echo OK: Syntax dictionary found: %MSLX_DOCUMENT_ROOT%\Docs\_Syntax_Dictionary.md
    ) else (
        echo INFO: Syntax dictionary not found for %MSLX_DOCUMENT_ROOT%. Run prepare_rag.bat "%MSLX_DOCUMENT_ROOT%".
    )
)

echo.
if "%ERRORS%"=="0" (
    echo Check completed. No blocking errors found.
    exit /b 0
) else (
    echo Check completed with errors.
    exit /b 1
)

