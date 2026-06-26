@echo off
chcp 65001 >nul
setlocal

set MODE=%~1
set DOCUMENT_ROOT=%~2
set WITH_QDRANT=1
set PREPARE_DB=0

if "%MODE%"=="" set MODE=full

if /I "%MODE%"=="minimal" (
    set WITH_QDRANT=0
) else if /I "%MODE%"=="with-db" (
    set PREPARE_DB=1
) else if /I "%MODE%"=="rag" (
    set PREPARE_DB=1
) else if /I "%MODE%"=="full-db" (
    set PREPARE_DB=1
) else if /I "%MODE%"=="full" (
    set WITH_QDRANT=1
) else (
    if exist "%MODE%" (
        set PREPARE_DB=1
        set DOCUMENT_ROOT=%MODE%
        set MODE=with-db
    ) else (
        echo ERROR: unknown setup mode: %MODE%
        echo Usage:
        echo   setup.bat minimal
        echo   setup.bat
        echo   setup.bat with-db "C:\Path\To\Document"
        exit /b 1
    )
)

if "%PREPARE_DB%"=="1" (
    if "%DOCUMENT_ROOT%"=="" (
        echo Enter Mobile SMARTS database Document folder path.
        echo Example: C:\Cleverence\Databases\MyBase\Document
        set /p "DOCUMENT_ROOT=Document folder: "
    )
    if "%DOCUMENT_ROOT%"=="" (
        echo ERROR: Document folder is required for %MODE% mode.
        exit /b 1
    )
    if not exist "%DOCUMENT_ROOT%" (
        echo ERROR: Document folder not found: %DOCUMENT_ROOT%
        exit /b 1
    )
)

echo ========================================================
echo MSLX Tools: setup
echo ========================================================
if "%WITH_QDRANT%"=="0" (
    echo Mode: minimal MCP server without Qdrant/RAG
) else if "%PREPARE_DB%"=="1" (
    echo Mode: full install with Qdrant/RAG and database artifacts
    echo Document root: %DOCUMENT_ROOT%
) else (
    echo Mode: full install with Qdrant/RAG
)
echo.

echo [1/7] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python was not found in PATH. Install Python 3.10+ and retry.
    exit /b 1
)
python --version

if "%WITH_QDRANT%"=="1" (
    echo.
    echo [2/7] Starting Qdrant...
    docker compose up -d
    if errorlevel 1 (
        echo docker compose failed, trying legacy docker-compose...
        docker-compose up -d
        if errorlevel 1 (
            echo ERROR: Qdrant startup failed. Check Docker Desktop or run setup.bat minimal.
            exit /b 1
        )
    )
) else (
    echo.
    echo [2/7] Skipping Qdrant. RAG search will require Qdrant later.
)

echo.
echo [3/7] Creating Python virtual environment...
if not exist ".venv" (
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: failed to create .venv.
        exit /b 1
    )
) else (
    echo .venv already exists, skipping.
)

echo.
echo [4/7] Installing Python dependencies...
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: pip install failed.
    exit /b 1
)

echo.
echo [5/7] Creating .env from template...
if not exist ".env" (
    copy .env.example .env >nul
    echo Created .env. Fill local paths and optional API keys.
) else (
    echo .env already exists, skipping.
)

if "%PREPARE_DB%"=="1" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$path = '%DOCUMENT_ROOT%'; $envFile = '.env'; $lines = if (Test-Path -LiteralPath $envFile) { Get-Content -LiteralPath $envFile -Encoding UTF8 } else { @() }; $found = $false; $out = foreach ($line in $lines) { if ($line -match '^MSLX_DOCUMENT_ROOT=') { $found = $true; 'MSLX_DOCUMENT_ROOT=' + $path } else { $line } }; if (-not $found) { $out += 'MSLX_DOCUMENT_ROOT=' + $path }; Set-Content -LiteralPath $envFile -Value $out -Encoding UTF8"
    if errorlevel 1 (
        echo WARNING: failed to update MSLX_DOCUMENT_ROOT in .env.
    ) else (
        echo Updated MSLX_DOCUMENT_ROOT in .env.
    )
)

echo.
echo [6/7] Building Mobile SMARTS syntax checker...
powershell -NoProfile -ExecutionPolicy Bypass -File ".\MobileSmartsSyntaxChecker\build.ps1"
if errorlevel 1 (
    echo WARNING: syntax checker build failed.
    echo Check .\MobileSmartsSyntaxChecker\README.md and build it manually.
) else (
    echo Syntax checker built successfully.
)

if "%PREPARE_DB%"=="1" (
    echo.
    echo [7/7] Preparing database artifacts...
    call prepare_rag.bat "%DOCUMENT_ROOT%"
    if errorlevel 1 (
        echo ERROR: database artifact generation failed.
        exit /b 1
    )
) else (
    echo.
    echo [7/7] Skipping database artifacts. Run setup.bat with-db "C:\Path\To\Document" when a database path is available.
)

echo.
echo Running post-install check...
call check.bat
if errorlevel 1 (
    echo WARNING: check.bat reported blocking errors. Review messages above.
) else (
    echo OK: post-install check passed.
)

echo ========================================================
echo Setup completed.
echo ========================================================
echo Next steps:
echo 1. Open .env and check MOBILESMARTS_DIR points to Cleverence.Parsing.dll.
echo 2. For Codex, copy examples\codex-config.toml into %%USERPROFILE%%\.codex\config.toml and adjust paths.
echo 3. Restart Codex and ask it to call validate_mslx_syntax with source 1+1.
if "%PREPARE_DB%"=="1" (
    echo 4. Open Vector_dev\web_rag.py and index %DOCUMENT_ROOT%\Cleaned_Markdown for semantic_search_syntax.
) else (
    echo 4. To generate database artifacts later, run setup.bat with-db "C:\Path\To\Document".
)
echo.
echo Minimal install command:        setup.bat minimal
echo Full install command:           setup.bat
echo Full install with database:     setup.bat with-db "C:\Path\To\Document"
echo ========================================================
pause
