@echo off
rem Wrapper do comando `pitagoras` para Windows, apontando para o repositorio.
rem Pacote sem dependencias: roda com o Python do sistema, sem venv.
rem
rem NAO TESTADO em uma maquina Windows de verdade.
rem
rem GASTOS_RAIZ e preenchido por scripts\instalar.ps1 na copia gerada em
rem %LOCALAPPDATA%\pitagoras\bin\pitagoras.cmd -- cada instalacao aponta pro
rem clone de onde rodou o instalador. Rodar este arquivo direto da fonte,
rem sem instalar, exige a variavel definida no ambiente.
setlocal
if "%GASTOS_RAIZ%"=="" set "GASTOS_RAIZ=__GASTOS_RAIZ__"
if "%GASTOS_RAIZ%"=="__GASTOS_RAIZ__" (
    echo GASTOS_RAIZ nao definido. Rode scripts\instalar.ps1, ou defina >&2
    echo GASTOS_RAIZ apontando para a raiz deste repositorio. >&2
    exit /b 1
)
python -c "import sys; sys.path.insert(0, r'%GASTOS_RAIZ%'); from gastos.cli import main; sys.exit(main())" %*
