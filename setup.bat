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
        echo ОШИБКА: неизвестный режим установки: %MODE%
        echo Использование:
        echo   setup.bat minimal
        echo   setup.bat
        echo   setup.bat with-db "C:\Path\To\Document"
        exit /b 1
    )
)

if "%PREPARE_DB%"=="1" (
    if "%DOCUMENT_ROOT%"=="" (
        echo Укажите путь к папке Document базы Mobile SMARTS.
        echo Пример: C:\Cleverence\Databases\MyBase\Document
        set /p "DOCUMENT_ROOT=Папка Document: "
    )
    if "%DOCUMENT_ROOT%"=="" (
        echo ОШИБКА: для режима %MODE% требуется путь к папке Document.
        exit /b 1
    )
    if not exist "%DOCUMENT_ROOT%" (
        echo ОШИБКА: папка Document не найдена: %DOCUMENT_ROOT%
        exit /b 1
    )
)

echo ========================================================
echo MSLX Tools: установка
echo ========================================================
if "%WITH_QDRANT%"=="0" (
    echo Режим: minimal, MCP-сервер без Qdrant/RAG
) else if "%PREPARE_DB%"=="1" (
    echo Режим: полная установка с Qdrant/RAG и артефактами базы
    echo Папка Document: %DOCUMENT_ROOT%
) else (
    echo Режим: полная установка с Qdrant/RAG
)
echo.

echo [1/7] Проверка Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo ОШИБКА: Python не найден в PATH. Установите Python 3.10+ и повторите запуск.
    exit /b 1
)
python --version

if "%WITH_QDRANT%"=="1" (
    echo.
    echo [2/7] Запуск Qdrant...
    docker compose up -d
    if errorlevel 1 (
        echo docker compose завершился с ошибкой, пробую legacy-команду docker-compose...
        docker-compose up -d
        if errorlevel 1 (
            echo ОШИБКА: Qdrant не запущен. Проверьте Docker Desktop или используйте setup.bat minimal.
            exit /b 1
        )
    )
) else (
    echo.
    echo [2/7] Qdrant пропущен. Для RAG-поиска Qdrant понадобится позже.
)

echo.
echo [3/7] Создание виртуального окружения Python...
if not exist ".venv" (
    python -m venv .venv
    if errorlevel 1 (
        echo ОШИБКА: не удалось создать .venv.
        exit /b 1
    )
) else (
    echo .venv уже существует, шаг пропущен.
)

echo.
echo [4/7] Установка Python-зависимостей...
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo ОШИБКА: pip install завершился с ошибкой.
    exit /b 1
)

echo.
echo [5/7] Создание .env из шаблона...
if not exist ".env" (
    copy .env.example .env >nul
    echo Файл .env создан. Заполните локальные пути и необязательные API-ключи.
) else (
    echo .env уже существует, шаг пропущен.
)

if "%PREPARE_DB%"=="1" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$path = '%DOCUMENT_ROOT%'; $envFile = '.env'; $lines = if (Test-Path -LiteralPath $envFile) { Get-Content -LiteralPath $envFile -Encoding UTF8 } else { @() }; $found = $false; $out = foreach ($line in $lines) { if ($line -match '^MSLX_DOCUMENT_ROOT=') { $found = $true; 'MSLX_DOCUMENT_ROOT=' + $path } else { $line } }; if (-not $found) { $out += 'MSLX_DOCUMENT_ROOT=' + $path }; Set-Content -LiteralPath $envFile -Value $out -Encoding UTF8"
    if errorlevel 1 (
        echo ПРЕДУПРЕЖДЕНИЕ: не удалось обновить MSLX_DOCUMENT_ROOT в .env.
    ) else (
        echo MSLX_DOCUMENT_ROOT обновлен в .env.
    )
)

echo.
echo [6/7] Сборка проверщика синтаксиса Mobile SMARTS...
powershell -NoProfile -ExecutionPolicy Bypass -File ".\MobileSmartsSyntaxChecker\build.ps1"
if errorlevel 1 (
    echo ПРЕДУПРЕЖДЕНИЕ: сборка проверщика синтаксиса завершилась с ошибкой.
    echo Проверьте .\MobileSmartsSyntaxChecker\README.md и соберите его вручную.
) else (
    echo Проверщик синтаксиса успешно собран.
)

if "%PREPARE_DB%"=="1" (
    echo.
    echo [7/7] Подготовка артефактов базы...
    call prepare_rag.bat "%DOCUMENT_ROOT%"
    if errorlevel 1 (
        echo ОШИБКА: генерация артефактов базы завершилась с ошибкой.
        exit /b 1
    )
) else (
    echo.
    echo [7/7] Артефакты базы пропущены. Когда путь к базе будет известен, выполните setup.bat with-db "C:\Path\To\Document".
)

echo.
echo Запуск проверки после установки...
call check.bat
if errorlevel 1 (
    echo ПРЕДУПРЕЖДЕНИЕ: check.bat нашел блокирующие ошибки. Проверьте сообщения выше.
) else (
    echo OK: проверка после установки пройдена.
)

echo ========================================================
echo Установка завершена.
echo ========================================================
echo Следующие шаги:
echo 1. Откройте .env и проверьте, что MOBILESMARTS_DIR указывает на папку с Cleverence.Parsing.dll.
echo 2. Для Codex скопируйте examples\codex-config.toml в %%USERPROFILE%%\.codex\config.toml и поправьте пути.
echo 3. Перезапустите Codex и попросите его вызвать validate_mslx_syntax с source 1+1.
if "%PREPARE_DB%"=="1" (
    echo 4. Откройте Vector_dev\web_rag.py и проиндексируйте %DOCUMENT_ROOT%\Cleaned_Markdown для semantic_search_syntax.
) else (
    echo 4. Чтобы позже создать артефакты базы, выполните setup.bat with-db "C:\Path\To\Document".
)
echo.
echo Быстрая minimal-установка:       setup.bat minimal
echo Полная установка:                setup.bat
echo Полная установка с базой:        setup.bat with-db "C:\Path\To\Document"
echo ========================================================
pause
