@echo off
REM Wintermute Digest — Manual Runner
REM Double-click to run the digest and log output to digest_log.txt

set SCRIPT_DIR=%~dp0
set LOG_FILE=%SCRIPT_DIR%digest_log.txt

echo. >> "%LOG_FILE%"
echo =============================== >> "%LOG_FILE%"
echo Run started: %DATE% %TIME% >> "%LOG_FILE%"
echo =============================== >> "%LOG_FILE%"

python "%SCRIPT_DIR%news_digest.py" >> "%LOG_FILE%" 2>&1

if %ERRORLEVEL% EQU 0 (
    echo Run completed successfully. >> "%LOG_FILE%"
) else (
    echo Run FAILED with error code %ERRORLEVEL%. >> "%LOG_FILE%"
)
