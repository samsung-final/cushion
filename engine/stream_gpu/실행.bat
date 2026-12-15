@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 크롬 대신 다른 브라우저(예: Aside)로 열려면 아래 줄 맨 앞 rem을 지우고 실행 파일 경로를 적으세요
rem set BROWSER=C:\경로\Aside.exe
rem 잡음 제거를 켜려면(듣는 사람 쪽 소리만, 16ms 더 늦음) 아래 줄 맨 앞 rem을 지우세요
rem set DENOISE=1
rem 대시보드와 연결(상담원 화면의 변환 설정을 따르고, 통화 기록을 보냄): 아래 세 줄 맨 앞 rem을 지우고 Kafka 주소·상담원 번호를 적으세요
rem set CUSHION_ALL=1
rem set KAFKA_BOOTSTRAP=192.168.0.10:9092
rem set AGENT_ID=agent-001
rem 통화 받아 적기(통합 시연 CUSHION_ALL=1과 함께): 아래 줄 맨 앞 rem을 지우기. stt 폴더의 Whisper를 읽음(인터넷 안 씀)
rem set STT=1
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
rem 대시보드 연결(KAFKA_BOOTSTRAP을 정했을 때)에는 Kafka 라이브러리가 필요. 이미 설치한 PC도 여기서 한 번 받는다
if defined KAFKA_BOOTSTRAP (
  ".venv\Scripts\python" -c "import confluent_kafka" 2>nul || ".venv\Scripts\python" -m pip install confluent-kafka
)
rem 욕설 필터(CUSHION_ALL=1)·통화 받아 적기(STT=1)에는 transformers가 필요(kws·stt의 requirements-extra.txt, 같은 버전). 이미 있으면 건너뜀
if "%CUSHION_ALL%%STT%" neq "" (
  ".venv\Scripts\python" -c "import transformers" 2>nul || ".venv\Scripts\python" -m pip install -r stt\requirements-extra.txt
)
echo [2/2] 서버 시작. 처음 한 번은 모델 1.3GB를 내려받습니다.
".venv\Scripts\python" server.py
pause
exit /b
:err
echo 설치에 실패했습니다. 위 오류 메시지를 확인하세요.
pause
