"""O modo diagnóstico para antes da busca e da cópia. Sem navegador."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from canvas_remote.canvas_actions import RunLog
from canvas_remote.collect_flow import _MODULES, _coletar_modulo, run
from canvas_remote.session_publish import PublishConfig


class DiagnosticoRedeTest(unittest.TestCase):
    def test_para_antes_da_busca_e_da_copia(self) -> None:
        etapas: list[str] = []
        spec = next(item for item in _MODULES if item["modulo"] == "academico")

        def marcar(nome):
            def _acao(*_args, **_kwargs):
                etapas.append(nome)
                if nome == "releitura":
                    return type("View", (), {"shot_w": 10, "shot_h": 10})()
                if nome == "bem_vindo":
                    return "selecionado"
                return None

            return _acao

        with (
            patch("canvas_remote.collect_flow.open_consulta", marcar("menu")),
            patch("canvas_remote.collect_flow._confirmar_modulo", marcar("confirmacao")),
            patch("canvas_remote.collect_flow._selecionar_bem_vindo", marcar("bem_vindo")),
            patch("canvas_remote.collect_flow.open_rede", marcar("rede")),
            patch("canvas_remote.collect_flow.refresh", marcar("releitura")),
            patch("canvas_remote.collect_flow.read_region", lambda *_args, **_kwargs: []),
            patch("canvas_remote.collect_flow.network_panel_open", lambda *_args, **_kwargs: True),
            patch("canvas_remote.collect_flow._gerar_consulta_200", marcar("busca")),
            patch("canvas_remote.collect_flow.copy_request_bash", marcar("copia")),
        ):
            item, header = _coletar_modulo(object(), spec, RunLog(), 0, ate="rede")
        self.assertEqual(etapas, ["menu", "confirmacao", "bem_vindo", "rede", "releitura"])
        self.assertEqual(item, {})
        self.assertEqual(header, "")

    def test_fluxo_sem_diagnostico_continua_ate_a_copia(self) -> None:
        etapas: list[str] = []
        spec = next(item for item in _MODULES if item["modulo"] == "academico")

        def marcar(nome):
            def _acao(*_args, **_kwargs):
                etapas.append(nome)
                if nome == "copia":
                    return {"cookie": "nao", "http": "-", "classe": "simulada", "autenticado": "nao"}
                return None

            return _acao

        with (
            patch("canvas_remote.collect_flow.open_consulta", marcar("menu")),
            patch("canvas_remote.collect_flow._confirmar_modulo", marcar("confirmacao")),
            patch("canvas_remote.collect_flow.open_rede", marcar("rede")),
            patch("canvas_remote.rede_limpa.limpar_rede", marcar("limpar")),
            patch("canvas_remote.rede_limpa.confirmar_vazia", marcar("vazia")),
            patch("canvas_remote.collect_flow.refresh", return_value=object()),
            patch("canvas_remote.collect_flow._button", return_value=object()),
            patch("canvas_remote.collect_flow._click_button", marcar("busca")),
            patch("canvas_remote.rede_limpa.aguardar_requisicao_nova", marcar("nova")),
            patch("canvas_remote.collect_flow._gerar_consulta_200", side_effect=AssertionError("atalho")),
            patch("canvas_remote.collect_flow.copy_request_bash", marcar("copia")),
        ):
            _coletar_modulo(object(), spec, RunLog(), None)
        # 02/12: a Rede é limpa e confirmada vazia antes de um único Buscar (sem "ja visivel").
        self.assertEqual(etapas, ["menu", "confirmacao", "rede", "limpar", "vazia", "busca", "nova", "copia"])

    def test_run_diagnostico_nao_publica(self) -> None:
        publicados: list[str] = []

        class _Pw:
            def stop(self) -> None:
                return None

        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow._coletar_modulo", return_value=({}, "")),
            patch("canvas_remote.collect_flow._consulta_funcional", side_effect=AssertionError("consulta")),
            patch("canvas_remote.collect_flow.publish_validated", side_effect=lambda *_a, **_k: publicados.append("x")),
        ):
            codigo = run(
                "http://127.0.0.1:9",
                timeout_sec=5,
                publish_config=PublishConfig(False, "", ""),
                ate="rede",
            )
        self.assertEqual(codigo, 0)
        self.assertEqual(publicados, [])


if __name__ == "__main__":
    unittest.main()
