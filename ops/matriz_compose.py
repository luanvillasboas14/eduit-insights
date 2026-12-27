"""docker compose config real, valores ficticios: opcoes desligadas, individuais e todas as combinacoes."""
import itertools,json,os,subprocess,sys
from concurrent.futures import ThreadPoolExecutor
R=sys.argv[1]
EX=["SIAA_RECONEXAO_WINDOWS_APP","SIAA_REDE_CONFIRMACAO_LENTA","SIAA_RENOVACAO_CLASSIFICACAO_TECNICA","SIAA_RENOVACAO_PRAZOS_C","SIAA_RENOVACAO_EXTENSAO_VM"]
AP=["SIAA_RENOVACAO_CLASSIFICACAO_TECNICA","SIAA_RENOVACAO_PRAZOS_C","SIAA_RENOVACAO_EXTENSAO_VM"]
PROD_AP=["SIAA_RENOVACAO_REPETICAO","SIAA_RENOVACAO_ABERTURA","SIAA_RENOVACAO_REPETICAO_TECNICA","SIAA_RENOVACAO_PRIORIDADE_ACADEMICO"]
FE={"SIAA_AVD_URL":"https://exemplo.invalid/avd","SIAA_LOGIN_ACCOUNT":"ficticia"}
FA={"SIAA_SESSION_TOKEN":"ficticio","SUPABASE_URL":"https://exemplo.invalid","SUPABASE_KEY":"x","EDUIT_API_TOKEN":"y"}
def cfg(arv,arq,env):
    e={k:v for k,v in os.environ.items() if not k.startswith(("SIAA_","SUPABASE","EDUIT"))}; e.update(env)
    p=subprocess.run(["docker","compose","--project-directory",f"{R}/{arv}/{os.path.dirname(arq)}","-p","x","-f",f"{R}/{arv}/{arq}","config","--format","json"],capture_output=True,text=True,env=e,encoding="utf-8")
    if p.returncode: raise SystemExit(p.stderr)
    return json.loads(p.stdout.replace(arv,"ARV"))
def combos(l): return [c for n in range(len(l)+1) for c in itertools.combinations(l,n)]
erros=0; tp=ThreadPoolExecutor(6)
def ver(ok,msg):
    global erros
    if not ok: erros+=1; print("ERRO",msg)
ex_prod={}; 
for ren in ("","1"):
    base={**FE,"SIAA_RENOVACAO":ren}
    a=cfg("exec-prod","linux/executor/compose.yml",base); b=cfg("exec-integ","linux/executor/compose.yml",base)
    eb=b["services"]["executor"]["environment"]; novos={k:eb.pop(k) for k in EX if k in eb}
    ver(novos=={k:"" for k in EX},("novos",novos)); ver(a==b,f"executor padrao difere ren={ren}")
    print(f"executor RENOVACAO={ren!r}: padrao == producao exceto 5 opcoes vazias:",a==b)
def um(c): return c,cfg("exec-integ","linux/executor/compose.yml",{**FE,**{k:"1" for k in c}})["services"]["executor"]["environment"]
n=0
for c,e in tp.map(um,combos(EX)):
    n+=1; ver({k:e[k] for k in EX}=={k:("1" if k in c else "") for k in EX},c); ver(e["SIAA_SESSION_PUBLISH"]=="0" and e["SIAA_SESSION_URL"]=="",("publish",c))
print("executor combinacoes conferidas:",n)
SV=("keepalive","session-api","alertas")
for liga in ({},{k:"1" for k in PROD_AP}):
    a=cfg("api-prod","docker-compose.yml",{**FA,**liga}); b=cfg("api-integ","docker-compose.yml",{**FA,**liga})
    for s in SV:
        nv={k:b["services"][s]["environment"].pop(k) for k in AP}; ver(nv=={k:"0" for k in AP},(s,nv))
    ver(a==b,"api padrao difere"); print("api opcoes de producao",'ligadas' if liga else 'ausentes',": padrao == producao exceto 3 opcoes em 0:",a==b)
def ua(c): return c,cfg("api-integ","docker-compose.yml",{**FA,**{k:"1" for k in c}})["services"]
n=0
for c,s in tp.map(ua,combos(AP+PROD_AP)):
    n+=1
    for v in SV: ver(all(s[v]["environment"][k]==("1" if k in c else "0") for k in AP+PROD_AP),(v,c))
    ver(not any(k in s["insights-api"]["environment"] for k in AP+PROD_AP),("painel",c))
print("api combinacoes conferidas:",n); print("ERROS",erros); sys.exit(bool(erros))
