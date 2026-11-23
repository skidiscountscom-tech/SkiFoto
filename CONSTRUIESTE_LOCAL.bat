@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  SkiFoto - construire locala (alternativa la GitHub)
echo ============================================
python --version >nul 2>&1 || (echo Python nu este instalat. Vezi manualul. & pause & exit /b 1)
python -m pip install -r requirements.txt pyinstaller || (pause & exit /b 1)
if not exist models\isnet-general-use.onnx (
  echo Descarc modelul AI - 180 MB...
  powershell -NoProfile -Command "New-Item -ItemType Directory -Force models | Out-Null; Invoke-WebRequest -Uri https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx -OutFile models\isnet-general-use.onnx"
)
pyinstaller SkiFoto.spec --noconfirm || (pause & exit /b 1)
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
  echo Gata: Output\SkiFoto_Setup.exe
) else (
  echo Gata: dist\SkiFoto\SkiFoto.exe  ^(pentru installer instaleaza Inno Setup 6^)
)
pause
