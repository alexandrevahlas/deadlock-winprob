@echo off
rem Double-click to start. The first time it installs uv, which runs the program, after asking.
cd /d "%~dp0"
set PYTHONUTF8=1
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set "page="
where uv >nul 2>nul || call :install
where uv >nul 2>nul || goto end
echo Starting. The first time takes a few minutes.

:start
rem In one block, read before it runs, so that an update can change this file. 75: updated, start again.
(
    uv run --frozen winprob start %page%
    if errorlevel 75 if not errorlevel 76 (
        set "page=--no-browser"
        goto start
    )
    goto end
)

:install
set "answer="
set /p "answer=This needs uv, a free tool from astral.sh. Install it? [y/N] "
if /i "%answer:~0,1%"=="y" powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
exit /b

:end
pause
