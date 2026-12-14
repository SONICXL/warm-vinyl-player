@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================
echo   Сборка Warm Vinyl Player в .exe
echo ==========================================

set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [Ошибка] Не найдено окружение .venv в папке со скриптом!
    pause
    exit /b 1
)

echo [1/3] Проверяю зависимости и PyInstaller...
"%VENV_PY%" -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo [Ошибка] Не удалось установить пакеты.
    pause
    exit /b 1
)

echo [2/3] Очищаю прошлую сборку...
if exist "build" rmdir /s /q "build"
if exist "dist\WarmVinylPlayer" rmdir /s /q "dist\WarmVinylPlayer"
if exist "WarmVinylPlayer.spec" del /q "WarmVinylPlayer.spec"

echo [3/3] Собираю .exe...
"%VENV_PY%" -m PyInstaller ^
    --noconfirm ^
    --onedir ^
    --windowed ^
    --name "WarmVinylPlayer" ^
    --collect-data librosa ^
    --collect-data lazy_loader ^
    --collect-all soundfile ^
    --collect-all syncedlyrics ^
    --collect-all curl_cffi ^
    --collect-all bs4 ^
    --collect-binaries soxr ^
    --hidden-import audioread ^
    --hidden-import scipy._lib.messagestream ^
    main.py

if errorlevel 1 (
    echo.
    echo [Ошибка] Сборка завершилась с ошибкой.
    pause
    exit /b 1
)

if not exist "dist\WarmVinylPlayer\tracks" mkdir "dist\WarmVinylPlayer\tracks"

echo.
echo ==========================================
echo   Готово! Папка: dist\WarmVinylPlayer\
echo ==========================================
pause