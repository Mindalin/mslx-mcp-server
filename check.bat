@echo off
chcp 65001 >nul
setlocal

set ERRORS=0

echo ========================================================
echo MSLX Tools: проверка окружения
echo ========================================================

if not exist ".venv\Scripts\python.exe" (
    echo ОШИБКА: виртуальное окружение .venv не найдено. Сначала выполните setup.bat.
    set ERRORS=1
) else (
    echo OK: виртуальное окружение Python найдено.
)

if not exist ".env" (
    echo ПРЕДУПРЕЖДЕНИЕ: файл .env не найден. Скопируйте .env.example в .env и заполните локальные пути.
) else (
    echo OK: файл .env найден.
)
if exist ".env" for /f "usebackq tokens=1,* delims==" %%A in (".env") do if "%%A"=="MSLX_DOCUMENT_ROOT" set MSLX_DOCUMENT_ROOT=%%B

if exist ".venv\Scripts\python.exe" (
    echo.
    echo [1/5] Проверка синтаксиса Python...
    .venv\Scripts\python.exe -m py_compile server.py cleverence_1c_tools.py tests\test_search.py tests\test_hybrid.py Vector_dev\web_rag.py Vector_dev\Qdrant_vector_ms_build.py Vector_dev\mslx_cleaning_for_RAG.py tools\generate_ms_dictionary.py
    if errorlevel 1 (
        echo ОШИБКА: проверка синтаксиса Python не пройдена.
        set ERRORS=1
    ) else (
        echo OK: проверка синтаксиса Python пройдена.
    )

    echo.
    echo [2/5] Проверка импорта сервера...
    .venv\Scripts\python.exe -c "import server; print('OK: импорт server выполнен')"
    if errorlevel 1 (
        echo ОШИБКА: импорт server завершился ошибкой.
        set ERRORS=1
    )
)

echo.
echo [3/5] Бинарный файл проверки синтаксиса...
if exist "MobileSmartsSyntaxChecker\bin\MobileSmartsSyntaxChecker.exe" (
    echo OK: MobileSmartsSyntaxChecker.exe найден.
) else (
    echo ПРЕДУПРЕЖДЕНИЕ: MobileSmartsSyntaxChecker.exe не найден. Выполните MobileSmartsSyntaxChecker\build.ps1 или setup.bat.
)

echo.
echo [4/5] Endpoint Qdrant...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri 'http://localhost:6333/collections'; if ($r.StatusCode -eq 200) { Write-Host 'OK: Qdrant отвечает.' } else { Write-Host ('ПРЕДУПРЕЖДЕНИЕ: Qdrant вернул HTTP ' + $r.StatusCode) } } catch { Write-Host 'ПРЕДУПРЕЖДЕНИЕ: Qdrant не отвечает. Это нормально для minimal-установки без RAG.' }"

echo.
echo [5/5] Артефакты клиентской базы...
if "%MSLX_DOCUMENT_ROOT%"=="" (
    echo ИНФО: MSLX_DOCUMENT_ROOT не задан. Для подготовки базы выполните prepare_rag.bat "C:\Path\To\Document".
) else (
    if exist "%MSLX_DOCUMENT_ROOT%\Cleaned_Markdown" (
        echo OK: Cleaned_Markdown найден: %MSLX_DOCUMENT_ROOT%\Cleaned_Markdown
    ) else (
        echo ИНФО: Cleaned_Markdown не найден для %MSLX_DOCUMENT_ROOT%. Выполните prepare_rag.bat "%MSLX_DOCUMENT_ROOT%".
    )
    if exist "%MSLX_DOCUMENT_ROOT%\Docs\_Syntax_Dictionary.md" (
        echo OK: словарь синтаксиса найден: %MSLX_DOCUMENT_ROOT%\Docs\_Syntax_Dictionary.md
    ) else (
        echo ИНФО: словарь синтаксиса не найден для %MSLX_DOCUMENT_ROOT%. Выполните prepare_rag.bat "%MSLX_DOCUMENT_ROOT%".
    )
)

echo.
if "%ERRORS%"=="0" (
    echo Проверка завершена. Блокирующих ошибок нет.
    exit /b 0
) else (
    echo Проверка завершена с ошибками.
    exit /b 1
)

