"""
Gera a versão em pasta do RelatorioVeteranos (Windows).

Gera em dist/RelatorioVeteranos/ — uma pasta com o executável + todas as DLLs.
O SmartScreen bloqueia MUITO menos essa versão do que o .exe único.

Uso:
    pip install pyinstaller
    python build_exe.py

Saída: dist/RelatorioVeteranos/  (zipar essa pasta e enviar)
"""
import PyInstaller.__main__

PyInstaller.__main__.run([
    "app_relatorios.py",
    "--onedir",  # pasta em vez de arquivo único
    "--name", "RelatorioVeteranos",
    "--console",
    "--collect-all", "openpyxl",
    "--collect-all", "waitress",
    "--clean",
    "--noconfirm",
])
