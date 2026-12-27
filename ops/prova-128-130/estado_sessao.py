"""Leitura única da sessão remota: DOM do Windows App e uma captura do canvas. Sem clique, tecla ou navegação.

Não imprime texto da tela. Uso no contêiner, com o código do executor no PYTHONPATH: python - < estado_sessao.py"""
import os

from canvas_remote import windows_app_estado as wae
from canvas_remote.canvas_actions import connect_avd, refresh
from canvas_remote.login_actions import observar

pw, page = connect_avd("http://127.0.0.1:9222")
try:
    print("windows_app", wae.classificar(wae.ler(page)))
    conta = os.environ.get("SIAA_LOGIN_ACCOUNT", "")
    vista = refresh(page)
    obs = observar(vista, url=page.url or "", configured=os.environ.get("SIAA_AVD_URL", ""), expected=conta,
                   confirmed=True, mark=lambda *_a: None)
    texto = (obs.blob or "").lower()
    print("canvas", obs.canvas_present, "estado", obs.state_id, "| sinais:",
          {k: k in texto for k in ("consulta", "financeiro", "academico", "expirada", "desconectad", "entrar")})
finally:
    pw.stop()
