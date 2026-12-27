#!/bin/sh
# Pacote: manifesto e imports, num contêiner descartável da imagem de produção, sem rede.
set -eu; . "$(dirname "$0")/comum.sh"
docker run --rm --network none --cpus 1 --memory 1g -v $P:/p:ro --entrypoint sh ${IMAGEM:-$IMG} -c '
set -e; mkdir -p /tmp/candidato; tar -xf /p/cand.tar -C /tmp/candidato; cd /tmp/candidato
sha256sum -c --quiet /p/manifesto.txt; [ "$(find mfa_totp_test src -type f | wc -l)" = "$(wc -l < /p/manifesto.txt)" ]; echo MANIFESTO_IGUAL $(wc -l < /p/manifesto.txt)
cd mfa_totp_test; SIAA_SESSION_PUBLISH=0 SIAA_SESSION_URL= PYTHONPATH=/tmp/candidato/mfa_totp_test:/tmp/candidato python - <<P
import importlib, os, pkgutil, sys, canvas_remote
mods=["canvas_remote."+m.name for m in pkgutil.iter_modules(canvas_remote.__path__)]+[f[:-3] for f in os.listdir(".") if f.endswith(".py") and not f.startswith("test_")]
falhas=[]
for m in sorted(mods):
    try: importlib.import_module(m)
    except Exception as e: falhas.append((m,repr(e)[:120]))
from canvas_remote import session_publish as s
print("IMPORTS",len(mods),"falhas",falhas,"publicacao",s.effective_publish_flag(),"url_vazia",not s.capture_publish_config().url)
sys.exit(bool(falhas) or str(s.effective_publish_flag()) != "0" or bool(s.capture_publish_config().url))
P'
