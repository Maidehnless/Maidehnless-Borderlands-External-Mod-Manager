@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || goto fail
set "PYTHONDONTWRITEBYTECODE=1"
set "PY=%~dp0Data\runtime\Scripts\python.exe"
if exist "%PY%" (
    "%PY%" -B -c "import struct,sys;sys.exit(not (struct.calcsize('P')==8 and (3,12) <= sys.version_info[:2] <= (3,14)))" >nul 2>&1
    if not errorlevel 1 goto local
)
for %%V in (3.14 3.13 3.12) do (
    py -%%V -B -c "import struct,sys;sys.exit(struct.calcsize('P')!=8)" >nul 2>&1
    if not errorlevel 1 (
        py -%%V -B portable.py || goto fail
        goto run
    )
)
python -B -c "import struct,sys;sys.exit(not (struct.calcsize('P')==8 and (3,12) <= sys.version_info[:2] <= (3,14)))" >nul 2>&1
if errorlevel 1 (
    echo Install 64-bit Python 3.12, 3.13 or 3.14 from python.org, including the Python launcher, then run again.
    goto fail
)
python -B portable.py || goto fail
goto run
:local
"%PY%" -B portable.py || goto fail
:run
echo Checking for MBEMM updates...
"%PY%" -B bootstrap.py || goto fail
exit /b 0
:fail
echo MBEMM could not start. See the error above.
pause
exit /b 1
