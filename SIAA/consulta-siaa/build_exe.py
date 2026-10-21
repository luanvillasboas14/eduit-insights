"""
Gera o executável portátil ConsultaSIAA.exe (Windows).

Uso:
    pip install pyinstaller
    python build_exe.py

Saída: dist/ConsultaSIAA.exe  (funciona em qualquer PC Windows, sem Python).
"""
import PyInstaller.__main__

PyInstaller.__main__.run([
    "app.py",
    "--onefile",
    "--name", "ConsultaSIAA",
    "--console",
    "--collect-all", "waitress",
    "--clean",
    "--noconfirm",
])
