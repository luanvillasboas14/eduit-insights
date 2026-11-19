"""Passa os JSON reais da API nova pela lista branca do painel (rotas reais, sem rede)."""
import json, os, sys
from pathlib import Path
from unittest.mock import patch
import flask
sys.path.insert(0, os.getcwd())
os.environ["SIAA_SESSION_URL"] = "https://session.test"
os.environ["SIAA_SESSION_TOKEN"] = "tok"
from routes.conexao_siaa import conexao_siaa_bp
src = Path(sys.argv[1]); dst = Path(sys.argv[2]); dst.mkdir(exist_ok=True)
class R:
    def __init__(s, c): s.status_code = 200; s._c = c
    def json(s): return s._c
app = flask.Flask(__name__); app.secret_key = "t"; app.register_blueprint(conexao_siaa_bp)
cli = app.test_client()
with cli.session_transaction() as s: s["role"] = "admin"
for f in sorted(src.glob("*-status.json")):
    nome = f.name[:-len("-status.json")]
    st = json.loads(f.read_text()); ex = json.loads((src / f"{nome}-execucoes.json").read_text())
    with patch("routes.conexao_siaa.requests.request", return_value=R(st)):
        a = cli.get("/api/conexao-siaa/renovacao/status").get_json()
    with patch("routes.conexao_siaa.requests.request", return_value=R(ex)):
        b = cli.get("/api/conexao-siaa/renovacao/execucoes?limite=5").get_json()
    (dst / f"{nome}.json").write_text(json.dumps({"status": a, "execucoes": b}))
    print(nome, "ok")
