"""Coleta sem login (R4, lado do executor). Desligada por padrão: ``SIAA_COLETA_SEM_LOGIN=1``.

A API pede ``sem_autenticacao=true`` só a quem anunciou ``CAPACIDADE`` na sondagem. Aqui:

1. o navegador precisa já estar aberto (nada é lançado);
2. a aba do Windows App precisa já estar no canvas (nenhum link é aberto, nada é clicado);
3. a árvore do menu do SIAA precisa ser lida em duas capturas seguidas (``portal_confirmado``);
4. qualquer outra situação encerra com ``exige_login``, antes de qualquer ação.

Segunda trava: com ``SIAA_PROIBIR_LOGIN=1`` no processo, os cofres de senha e de TOTP recusam a leitura.
Terceira trava: os pontos de envio (login local, recurso e remoto) param antes de qualquer tecla ou clique,
mesmo com a senha já preenchida pelo navegador.
"""

from __future__ import annotations

import os
import time

CAPACIDADE = "coleta_sem_login_v1"
PROIBIR_ENV = "SIAA_PROIBIR_LOGIN"
LEITURAS = 2
TENTATIVAS = 5


def confirmar_portal(cdp_url: str, mark, deadline: float, *, conectar=None, capturar=None, agora=time.monotonic,
                     dormir=time.sleep) -> bool:
    """True só com o portal autenticado em duas capturas seguidas. Só observa."""
    from canvas_remote import collect_flow as cf
    from canvas_remote.recuperacao import portal_confirmado

    conectar = conectar or cf.connect_avd
    capturar = capturar or cf.refresh
    pw = None
    try:
        pw, page = conectar(cdp_url)
        seguidas = 0
        for n in range(1, TENTATIVAS + 1):
            if agora() >= deadline:
                break
            view = capturar(page)
            try:
                cf._raise_if_expired(view)
            except cf.SessionExpired:
                mark("sem_login sessao expirada na tela")
                return False
            ok = portal_confirmado(cf._arvore_do_menu(view))
            seguidas = seguidas + 1 if ok else 0
            mark(f"sem_login leitura={n} portal={'sim' if ok else 'nao'}")
            if seguidas >= LEITURAS:
                return True
            dormir(1.0)
        return False
    except Exception as exc:  # noqa: BLE001 - sem confirmação não há coleta
        mark(f"sem_login indisponivel {type(exc).__name__}")
        return False
    finally:
        if pw is not None:
            pw.stop()


def proibido() -> bool:
    return os.environ.get(PROIBIR_ENV, "").strip() == "1"


def exigir_envio_permitido() -> None:
    """Terceira trava, logo antes de cada envio. Os cofres não cobrem a senha que o navegador já traz
    preenchida: ali bastaria um clique em Entrar."""
    if proibido():
        raise RuntimeError("envio de credencial proibido nesta execucao")
