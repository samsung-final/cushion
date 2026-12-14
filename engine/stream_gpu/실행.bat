@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 크롬 대신 다른 브라우저(예: Aside)로 열려면 아래 줄 맨 앞 rem을 지우고 실행 파일 경로를 적으세요
rem set BROWSER=C:\경로\Aside.exe
rem 잡음 제거를 켜려면(듣는 사람 쪽 소리만, 16ms 더 늦음) 아래 줄 맨 앞 rem을 지우세요
rem set DENOISE=1
if exist ".venv\Scripts\python.exe" goto run
echo [1/2] 처음 실행: 파이썬 환경을 만들고 PyTorch GPU판을 설치합니다. 10분 정도 걸립니다.
python -m venv .venv
if errorlevel 1 goto err
".venv\Scripts\python" -m pip install --upgrade pip
".venv\Scripts\python" -m pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
if errorlevel 1 goto err
".venv\Scripts\python" -m pip install numpy soundfile
if errorlevel 1 goto err
:run
echo [2/2] 서버 시작. 처음 한 번은 모델 1.3GB를 내려받습니다.
".venv\Scripts\python" server.py
pause
exit /b
:err
echo 설치에 실패했습니다. 위 오류 메시지를 확인하세요.
pause
