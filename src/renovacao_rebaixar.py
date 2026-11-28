"""Prepara o estado da renovação para voltar à versão anterior da API (rollback de binário).

Uso (no contêiner da session-api, com a renovação suspensa e sem execução ativa):
    python -m src.renovacao_rebaixar            # simula e lista o que mudaria
    python -m src.renovacao_rebaixar --aplicar  # grava (com cópia do arquivo atual ao lado)

Não imprime cookie, token nem dado de aluno: só códigos de erro e de bloqueio.
"""

from __future__ import annotations

import argparse
import json
import sys

from src import renovacao


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--aplicar", action="store_true")
    ns = args.parse_args(argv)
    try:
        r = renovacao.rebaixar_para_versao_anterior(aplicar=ns.aplicar)
    except renovacao.Recusa as exc:
        print(json.dumps(exc.corpo, ensure_ascii=False))
        return 1
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
