import json,sys,glob,collections,re
from pathlib import Path
D=Path(sys.argv[1]); LOGIN={"aprovar_entrada.png":"aprovar_entrada","aprovar_solicitacao.png":"aprovar_solicitacao","aprovar_solicitacao_sem_nao.png":"aprovar_solicitacao","entrar_office365.png":"entrar_office365","escolha_conta.png":"escolha_conta","inserir_codigo_botao_azul.png":"inserir_codigo","insira_senha.png":"insira_senha","janela_restaurada_aviso_restaurar.png":"desconhecida","janela_restaurada_aviso_restaurar_2.png":"desconhecida","logon_windows_fslogix.png":"desconhecida","siaa_caf_devtools_url_coberta.png":"siaa_autenticado","verifique_identidade.png":"verifique_identidade"}
R={}
for c in "124":
    for o in ("def","1","2"):
        p=D/f"r-c{c}-o{o}.jsonl"
        if p.exists(): R[c,o]=[json.loads(l) for l in open(p,encoding='utf-8')]
rot={r['certo'] for x in R.values() for r in x if r['g'].startswith('menu')}
def juiz(r):
    v,c=r['v'],r['certo']
    if str(v).startswith('ERRO'): return 'erro'
    if r['g']=='login': return 'certo' if v.split('|')[0]==LOGIN[r['n']] else ('recusa' if v.startswith('desconhecida') else 'falso')
    if v==c: return 'certo'
    if r['g'].startswith('menu'): return 'falso' if v in rot else 'recusa'
    return 'falso' if v=='ok' else 'recusa'
q=lambda l,p: sorted(l)[min(len(l)-1,int(p*len(l)))]
print("| CPUs | threads | grupo | n | certo | falso | recusa | mediana s | p95 s | máx s | CPU s/leitura | pico MB |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
G=("rede","rede_destacada","menu","menu_destacado","login")
for (c,o),x in R.items():
    for g in G:
        y=[r for r in x if r['g']==g]
        if not y: continue
        j=collections.Counter(map(juiz,y)); t=[r['s'] for r in y]
        print(f"| {c} | {o} | {g} | {len(y)} | {j['certo']} | {j['falso']} | {j['recusa']+j['erro']} | {q(t,.5):.2f} | {q(t,.95):.2f} | {max(t):.2f} | {sum(r['cpu'] for r in y)/len(y):.2f} | {max(r['rss'] for r in y)} |")
ref={}
dif=0;tot=0
for k,x in R.items():
    for r in x:
        tot+=1; a=ref.setdefault((r['g'],r['n']),r['v'])
        if a!=r['v']: dif+=1; print("DIFERENTE",k,r['g'],r['n'],a[:80],r['v'][:80])
print("leituras comparadas",tot,"itens",len(ref),"decisoes diferentes",dif)
