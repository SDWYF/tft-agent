@echo off
setlocal
pushd "%~dp0..\.." || exit /b 1
set "PYTHONUTF8=1"
python -X utf8 -B demo.py
set "code=%errorlevel%"
popd
if not "%~1"=="--batch" pause
exit /b %code%
