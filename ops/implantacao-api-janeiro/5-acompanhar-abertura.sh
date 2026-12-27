#!/bin/bash
# Só leitura. Situação da abertura de hoje e os critérios objetivos de volta da API.
A=banco_eduit_insights-session-api-1; C=banco_siaa-executor-linux-executor-1; v=0
mau() { echo "VOLTAR?  $1"; v=1; }
TZ=America/Sao_Paulo date "+%F %T"
for s in session-api keepalive alertas; do [ "$(docker inspect -f '{{.State.Running}} {{.RestartCount}}' banco_eduit_insights-$s-1)" = "true 0" ] || mau "$s parado ou reiniciando"; done
[ "$(docker inspect -f '{{.State.Running}}' $C)" = true ] && echo "executor no ar" || echo "AGIR     executor parado: docker start $C (não é motivo para voltar a API)"
docker logs --since 24h $A 2>&1 | grep -q Traceback && mau "erro no registro da session-api"
docker exec -i $A python - 2>/dev/null <<'P' || v=1
import json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone
H = {"Authorization": "Bearer " + os.environ.get("SIAA_SESSION_TOKEN", "")}
g = lambda p: json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:5056" + p, headers=H), timeout=15))
br = timezone(timedelta(hours=-3)); agora = datetime.now(br); ruim = []
hora = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(br)
s, a, k = g("/renovacao/status"), g("/availability"), g("/conexao/status")
print("sessões:", a.get("estado"), {m: (d["estado"], hora(d["ultima_verificacao"]).strftime("%d/%m %H:%M")) for m, d in k["modulos"].items() if m != "inscricoes" and d.get("ultima_verificacao")})
ep = s.get("episodio") or {}
print("renovação:", s["estado"], "| suspensa:", s["config"]["suspensa"], "| bloqueada:", ep.get("bloqueado"), "| Liberar pendente:", (s.get("alvos") or {}).get("liberar"))
ult = {}
for l in open("/app/cookies/renovacao_execucoes.jsonl", errors="replace"):
    try: e = json.loads(l)
    except ValueError: continue
    if hora(e["criada_em"]).date() == agora.date(): ult[e["id"]] = e
exs = [e for e in ult.values() if e["tipo"] == "automatica"]
for e in exs: print(" ", hora(e["criada_em"]).strftime("%H:%M"), e["estado"], "login", e.get("login"), "erro", e.get("erro"), "credencial", e.get("credenciais_enviadas"), {m: d.get("publicacao") for m, d in e["modulos"].items()})
RECUSA = ("credencial_rejeitada", "conta_bloqueada", "codigo_rejeitado", "solicitacao_negada", "autenticacao_recusada", "conta_divergente", "mfa_herdado_ou_ambiguo", "politica_inesperada")
if len(exs) > 3: ruim.append(f"{len(exs)} execuções automáticas no dia (máximo 3)")
if any(e.get("erro") in RECUSA or e["estado"] == "incerta" for e in exs[:-1]): ruim.append("nova execução depois de recusa ou resultado incerto")
visto = hora((s.get("executor") or {}).get("visto_em"))
aberta = agora.weekday() < 6 and (agora.hour, agora.minute) >= (7, 45)
if aberta and not exs and a.get("estado") == "expirada" and not s["config"]["suspensa"] and (agora - visto).total_seconds() < 180 and not ep.get("bloqueado"):
    ruim.append("sessão expirada, executor disponível e nenhuma renovação até 07:45")
print("executor visto há", int((agora - visto).total_seconds()), "s")
for r in ruim: print("VOLTAR? ", r)
sys.exit(1 if ruim else 0)
P
docker exec $C sh -c 'l=$(ls -t /estado/renovacao/rn-*.log | head -1); echo "último log: $(basename $l | cut -c1-11)"; grep -aE "login concluido|parado|coleta concluida|renovador rc=" $l | cut -c1-120'
[ $v = 0 ] && echo "VEREDITO: manter a API" || echo "VEREDITO: conferir e, se confirmado, 4-voltar.sh"
exit $v
