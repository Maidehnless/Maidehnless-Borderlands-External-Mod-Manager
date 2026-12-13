@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || goto fail
set "PYTHONDONTWRITEBYTECODE=1"
set "PY=.build-env\Scripts\python.exe"
if exist "%PY%" (
    "%PY%" -B -c "import sys; sys.exit(not (sys.maxsize > 2**32 and (3,12) <= sys.version_info[:2] <= (3,14)))" >nul 2>&1
    if not errorlevel 1 goto build
)
for %%V in (3.14 3.13 3.12) do (
    py -%%V -B -c "import sys; sys.exit(sys.maxsize <= 2**32)" >nul 2>&1
    if not errorlevel 1 (
        py -%%V -B -m venv .build-env || goto fail
        goto build
    )
)
python -B -c "import sys; sys.exit(not (sys.maxsize > 2**32 and (3,12) <= sys.version_info[:2] <= (3,14)))" >nul 2>&1
if errorlevel 1 (
    echo Install 64-bit Python 3.12, 3.13 or 3.14 from python.org with the Python launcher.
    goto fail
)
python -B -m venv .build-env || goto fail

:build
echo Installing build tools in .build-env ...
"%PY%" -m pip install --disable-pip-version-check -r requirements-build.txt || goto fail
echo Building MBEMM for Windows x64. This can take several minutes.
"%PY%" -B build_desktop.py || goto fail
echo Share dist\MBEMM-Windows-x64.zip
pause
exit /b 0

:fail
echo Build failed. Check the messages above. Do not share an older ZIP by mistake.
pause
exit /b 1
