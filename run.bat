@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem y2bk 실행. 처음이거나 requirements.txt가 바뀌었으면 먼저 설정(가상환경, 패키지, Claude Code)을 한다.
rem 설정을 마치면 requirements.txt를 .venv\setup_done.txt로 복사해 두고, 다음부터는 바로 실행한다.
set "VENV=.venv"
set "MARK=%VENV%\setup_done.txt"

if not exist "%MARK%" goto need_setup
fc /b requirements.txt "%MARK%" >nul 2>&1
if errorlevel 1 goto need_setup
goto run

:need_setup
call :setup
if errorlevel 1 (
    echo.
    echo 설정을 마치지 못했습니다. 위 메시지를 확인하세요.
    pause
    exit /b 1
)

:run
start "" "%VENV%\Scripts\pythonw.exe" main.py
exit /b 0


rem ---------------------------------------------------------------- 처음 설정
:setup
echo y2bk 처음 설정을 합니다. 몇 분 걸릴 수 있습니다.
echo.

rem 1. 파이썬 가상환경(.venv)
echo [1/3] 파이썬 가상환경
if exist "%VENV%\Scripts\python.exe" goto packages
set "PY="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto make_venv
python --version >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto make_venv
echo 파이썬이 설치돼 있지 않습니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요.
echo (설치 화면에서 'Add python.exe to PATH'를 켜세요)
exit /b 1
:make_venv
%PY% -m venv "%VENV%"
if errorlevel 1 exit /b 1

rem 2. 필요한 패키지(requirements.txt)
:packages
echo [2/3] 필요한 패키지 설치
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 exit /b 1

rem 3. Claude Code 설치와 로그인(원고 생성·표지 생성에 쓴다)
echo [3/3] Claude Code 확인
set "CLAUDE="
where claude >nul 2>&1
if not errorlevel 1 set "CLAUDE=claude"
if not defined CLAUDE if exist "%USERPROFILE%\.local\bin\claude.exe" set "CLAUDE=%USERPROFILE%\.local\bin\claude.exe"
if defined CLAUDE goto login
echo Claude Code가 설치돼 있지 않습니다.
choice /c YN /m "지금 설치할까요? 설치(Y) / 건너뛰기(N)"
if errorlevel 2 goto skip_claude
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://claude.ai/install.ps1 | iex"
set "CLAUDE=%USERPROFILE%\.local\bin\claude.exe"
if not exist "%CLAUDE%" (
    echo Claude Code를 설치하지 못했습니다.
    exit /b 1
)
:login
call "%CLAUDE%" auth status 2>nul | findstr /r /c:"loggedIn.: true" >nul
if not errorlevel 1 goto done
echo Claude에 로그인합니다. 브라우저가 열리면 원고 생성에 쓸 계정으로 로그인하세요.
call "%CLAUDE%" auth login
if errorlevel 1 exit /b 1

:done
copy /y requirements.txt "%MARK%" >nul
echo.
echo 설정을 마쳤습니다. y2bk를 시작합니다.
exit /b 0

:skip_claude
rem 표시 파일을 남기지 않아서, 다음 실행 때 다시 물어본다
echo Claude Code 없이 시작합니다. 원고 생성과 표지 생성은 Claude Code를 설치해야 쓸 수 있습니다.
timeout /t 3 >nul
exit /b 0
