@echo off
cd /d "%~dp0\.."
echo == Animal 20Q: Windows setup ==
where py >nul 2>nul
if errorlevel 1 (
  echo [!] Python not found. Install Python 3.12 from https://www.python.org/downloads/ and check "Add python.exe to PATH".
  pause
  exit /b 1
)
rem mediapipe works on Python 3.9-3.12. Use 3.12 if installed, otherwise default.
py -3.12 -m venv .venv >nul 2>nul
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if not exist .venv\Scripts\python.exe python -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo [!] Could not create .venv
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install "pygame-ce>=2.4" "numpy>=1.24" "openpyxl>=3.1" "pyserial>=3.5" "pytest>=7"
echo.
echo == face measurement (optional: game works without it) ==
.venv\Scripts\python -m pip install "mediapipe>=0.10.14"
if errorlevel 1 echo [i] mediapipe failed - face measurement off, height only. (Needs Python 3.9-3.12)
if not exist assets\models mkdir assets\models
if not exist assets\models\selfie_segmenter.tflite powershell -Command "Invoke-WebRequest -Uri https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite -OutFile assets\models\selfie_segmenter.tflite"
if not exist assets\models\face_landmarker.task powershell -Command "Invoke-WebRequest -Uri https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task -OutFile assets\models\face_landmarker.task"
echo.
echo == Done! Run: .\scripts\windows_run.bat --camera virtual --no-serial ==
pause
