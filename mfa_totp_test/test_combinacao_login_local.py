"""Regressão da combinação #28 (transação expirada) + #29 (login local durante "conectando").

Sem navegador e sem segredo. O sinal de credencial é o conjunto compartilhado da execução,
alimentado por ``complete_local(sent=...)``; nenhuma linha de log é lida para decidir.
"""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from canvas_remote.resource_connect import ResourceSnapshot

_CONTA = "aluno@example.com"
_LINK = "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions"
_MICROSOFT = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"


def _snap() -> ResourceSnapshot:
    return ResourceSnapshot(False, False, False, False, "nao_visivel")


class CombinacaoLoginLocalTest(unittest.TestCase):
    def _execute(self, recursos: list[str], locais: list[tuple[set[str], str]], entrada=_LINK):
        """``locais``: por chamada de complete_local, (ações gravadas em ``sent``, resultado)."""
        from canvas_remote import local_microsoft, login_actions

        pagina = MagicMock()
        pagina.url = entrada
        pagina.goto.side_effect = lambda url, **_k: None  # a transação nova continua no login local
        fila_rec = list(recursos)
        fila_loc = list(locais)
        chamadas_loc: list[int] = []
        settles: list[bool] = []
        marcas: list[str] = []
        relogio = {"t": 0.0}

        def settle(page, *_a, permitir_local=True, enviadas=None, **_k):
            settles.append(permitir_local)
            page.url = _LINK
            return page

        def recurso(page, *_a, **_k):
            st = fila_rec.pop(0)
            if st == "autenticar_local":
                page.url = _MICROSOFT
            return st, set(), False

        def completar(page, expected, deadline, *, mark, sent=None):
            chamadas_loc.append(1)
            acoes, resultado = fila_loc.pop(0)
            if sent is not None:
                sent.update(acoes)
            mark("acao generica sem significado para a trava")  # o texto do log não decide nada
            return resultado

        def dormir(s):
            relogio["t"] += s

        with (
            patch.object(login_actions.time, "monotonic", lambda: relogio["t"]),
            patch.object(login_actions.time, "sleep", dormir),
            patch("canvas_remote.canvas_actions.open_direct_link", return_value=(MagicMock(), pagina, False)),
            patch("canvas_remote.login_gate.readiness_line", return_value="pronto"),
            patch.object(login_actions, "configured_entry", return_value=_LINK),
            patch.object(login_actions, "configured_account", return_value=_CONTA),
            patch.object(login_actions, "settle_after_local", settle),
            patch("canvas_remote.resource_connect.open_resource", recurso),
            patch("canvas_remote.resource_connect.canvas_dispensa_recurso", return_value=False),
            patch("canvas_remote.resource_connect.read_resource_snapshot", return_value=_snap()),
            patch.object(login_actions, "fluxo_linux", return_value=True, create=True),
            patch.object(local_microsoft, "complete_local", completar),
            patch("builtins.print", lambda *a, **k: marcas.append(" ".join(str(x) for x in a))),
        ):
            rc = login_actions.execute("http://127.0.0.1:9222", timeout_sec=60)
        return rc, pagina, len(chamadas_loc), settles, " | ".join(marcas)

    def test_conectando_com_transacao_expirada_antes_de_credencial(self) -> None:
        rc, pagina, n, settles, log = self._execute(
            ["autenticar_local", "parado"],
            [({"use_senha"}, "desafio expirado"), ({"senha", "totp"}, "ok")])
        self.assertEqual(pagina.goto.call_count, 1)  # uma transação nova
        self.assertEqual(n, 2)
        self.assertEqual(settles, [True, False])  # depois da senha/TOTP, outro login local não envia nada
        self.assertIn("autenticacao microsoft local durante a conexao", log)
        self.assertNotIn("transacao expirada apos credencial", log)

    def test_login_reaparece_depois_de_senha_e_totp_sem_reenvio(self) -> None:
        rc, pagina, n, _s, log = self._execute(
            ["autenticar_local", "autenticar_local"], [({"senha", "totp"}, "ok")])
        self.assertEqual((rc, n, pagina.goto.call_count), (1, 1, 0))
        self.assertIn("parado autenticacao do windows app local repetida", log)

    def test_credencial_de_uma_falha_tambem_trava(self) -> None:
        """A credencial enviada numa tentativa que falhou ainda conta (o sinal é gravado no finally)."""
        from canvas_remote import login_actions

        enviadas: set[str] = set()

        def completar(page, expected, deadline, *, mark, sent=None):
            sent.add("senha")
            raise RuntimeError("falha depois da senha")

        with patch("canvas_remote.local_microsoft.complete_local", completar):
            with self.assertRaises(RuntimeError):
                login_actions._finish_local(MagicMock(), _CONTA, _LINK, 0.0, lambda _m: None, enviadas=enviadas)
        self.assertEqual(enviadas, {"senha"})

    def test_expirada_depois_da_senha_na_conexao_para_sem_reabrir(self) -> None:
        rc, pagina, n, _s, log = self._execute(
            ["autenticar_local"], [({"use_senha", "senha"}, "desafio expirado")])
        self.assertEqual((rc, n, pagina.goto.call_count), (1, 1, 0))
        self.assertIn("parado transacao expirada apos credencial", log)

    def test_aba_antiga_com_aviso_de_expiracao_na_entrada(self) -> None:
        """Caso de 21/11 antes da recuperação: aba no login com "sign-in timed out"."""
        rc, pagina, n, settles, _log = self._execute(
            ["parado"], [(set(), "desafio expirado"), ({"senha", "totp"}, "ok")], entrada=_MICROSOFT)
        self.assertEqual((pagina.goto.call_count, n), (1, 2))
        self.assertEqual(settles, [False])

    def test_complete_local_real_alimenta_o_sinal(self) -> None:
        from canvas_remote import local_microsoft as lm
        from canvas_remote import login_actions

        pagina = MagicMock()
        pagina.url = _MICROSOFT
        vistas = [lm.LocalView("senha_vazia", "confirmada"), lm.LocalView("codigo", "confirmada")]

        def ler(page, expected):
            if not vistas:
                page.url = _LINK
                return lm.LocalView("aguardando", "nao_visivel")
            return vistas.pop(0)

        enviadas: set[str] = set()
        with (
            patch.object(lm, "read_local", ler),
            patch.object(lm, "_perform", return_value=""),
            patch.object(lm.time, "sleep"),
        ):
            r = login_actions._finish_local(pagina, _CONTA, _LINK, 10**12, lambda _m: None, enviadas=enviadas)
        self.assertEqual(r, "ok")
        self.assertEqual(enviadas, {"senha", "totp"})


if __name__ == "__main__":
    unittest.main()
