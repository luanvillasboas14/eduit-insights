@echo off
title Recuperar Cookie SIAA
REM Botao "Recuperar Cookie SIAA" - roda o coletor sem depender de politica de execucao.
powershell -NoProfile -Command "iex (Get-Content '%USERPROFILE%\Documents\siaa\coletar.ps1' -Raw)"
echo.
echo (Pode fechar esta janela.)
pause >nul
