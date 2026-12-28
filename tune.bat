@echo off
rem Tuning of the search and time constants, one group of options per run.
rem usage:  tune.bat                         list the groups
rem         tune.bat build                   build zeval_tune.exe (-DTUNE, one thread unit; needs an "x64 Native Tools Command Prompt" and nasm.exe on PATH)
rem         tune.bat build "-DNAME=value"   the same with a switch set (in quotes)
rem         tune.bat GROUP [options]         search, time, movestogo: SPSA;  ply, qsee: matches between values
rem   e.g.  tune.bat search --workers 10     tune.bat search --workers 12 --resume     tune.bat ply --only T2,T6     tune.bat time --show
rem Ctrl+C stops a run.  An SPSA run goes on with --resume, matches with the same command.  All options: tools\tune_group.py
rem The start values are the defaults of zeval_tune.exe: build it again after every change of the source.
setlocal
cd /d "%~dp0"
if /i "%~1"=="build" goto build
python tools\tune_group.py %*
exit /b %errorlevel%

:build
if exist dist.tune_saved (echo ERROR: dist.tune_saved exists from an interrupted run - rename it back to dist first & exit /b 1)
if exist dist (move dist dist.tune_saved >nul || (echo ERROR: cannot move dist aside & exit /b 1))
set "NASMFLAGS=-DTUNE %~2"
set "NUNITS=1"
set "RC=0"
call build\build.bat > "%TEMP%\zeval_tune_build.log" 2>&1 || set "RC=1"
if "%RC%"=="0" (copy /y dist\zeval.exe zeval_tune.exe >nul || set "RC=2")
if exist dist rmdir /s /q dist
if exist dist.tune_saved move dist.tune_saved dist >nul
if "%RC%"=="0" echo built zeval_tune.exe
if "%RC%"=="1" echo ERROR: the build failed, see %TEMP%\zeval_tune_build.log
if "%RC%"=="2" echo ERROR: cannot write zeval_tune.exe: is a run using it?
exit /b %RC%
