"""Utilitário para semear (inicializar) a sessão do SIAA a partir do DevTools.

Fluxo:
  1. Faça login no portal SIAA pelo navegador.
  2. Abra DevTools (F12) → Network → clique em qualquer requisição autenticada.
  3. Na aba "Headers", copie o valor do cabeçalho `Cookie` completo.
  4. Execute: python semear_sessao.py [academico|financeiro]
  5. Cole o header copiado e pressione Enter.

O arquivo `cookies/<modulo>.txt` será gravado e o keep-alive poderá
retomar o trabalho de manutenção automática da sessão.

Uso:
    python semear_sessao.py academico
    python semear_sessao.py financeiro
    python semear_sessao.py              # pergunta interativamente
"""
from __future__ import annotations

import sys

from src.env_loader import load_project_env
from src import session_store

load_project_env()


def _ler_modulo_interativo() -> str:
    """Solicita interativamente o nome do módulo até receber um válido."""
    validos = ", ".join(session_store.VALID_MODULES)
    while True:
        modulo = input(f"Módulo [{validos}]: ").strip().lower()
        if session_store.is_valid_module(modulo) and not session_store.modulo_manual(modulo):
            return modulo
        print(
            f"  Módulo inválido: {modulo!r}. "
            f"Digite um dos seguintes: {validos}",
            flush=True,
        )


def main() -> int:
    """Ponto de entrada CLI."""
    # --- Determina o módulo ---
    if len(sys.argv) >= 2:
        modulo = sys.argv[1].strip().lower()
        if not session_store.is_valid_module(modulo) or session_store.modulo_manual(modulo):
            validos = ", ".join(session_store.VALID_MODULES)
            print(
                f"[ERRO] Módulo inválido: {modulo!r}. "
                f"Use um de: {validos}",
                flush=True,
            )
            return 1
    else:
        modulo = _ler_modulo_interativo()

    # --- Lê o header Cookie ---
    print(
        "\nCole o header Cookie do DevTools "
        "(Network > requisição > Cookie) e tecle Enter:",
        flush=True,
    )
    try:
        header = input().strip()
    except (EOFError, KeyboardInterrupt):
        print("\nOperação cancelada.", flush=True)
        return 1

    if not header:
        print(
            "[ERRO] Nenhum conteúdo recebido. "
            "Certifique-se de copiar o valor do cabeçalho Cookie antes de colar.",
            flush=True,
        )
        return 1

    # --- Valida presença obrigatória do JSESSIONID ---
    if "JSESSIONID" not in header:
        print(
            "[ERRO] O header colado não contém JSESSIONID.\n"
            "       Faça login no SIAA antes de copiar o cabeçalho Cookie.",
            flush=True,
        )
        return 1

    # --- Grava no arquivo do módulo ---
    try:
        caminho = session_store.save_module_cookies(modulo, header)
    except ValueError as exc:
        print(f"[ERRO] Não foi possível gravar: {exc}", flush=True)
        return 1

    print(
        f"[OK] {modulo}: {len(header)} chars gravados em {caminho} "
        f"(JSESSIONID presente)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
