"""Extrai, do histórico da API e dos logs do executor, só o necessário para a auditoria.

Uso (no servidor, leitura apenas):
  python3 extrair_etapas.py <renovacao_execucoes.jsonl> <dir_logs> [<dir_logs> ...] > etapas_por_execucao.tsv

Saída sanitizada: horário, id curto da execução, estado, erro, etapa e motivo da parada (só letras),
quantidade de leituras "tipo_nao_xhr", presença de divisores da Rede (#86), login completo e a
sequência de etapas com ok/x. Nunca copia URL, cookie, cURL, ViewState, nomes ou dados de alunos.
"""
import collections, glob, json, os, re, sys


def main(execs_path, dirs):
    ult = {}
    with open(execs_path, encoding="utf-8") as f:
        for linha in f:
            try:
                d = json.loads(linha)
            except ValueError:
                continue
            if d.get("id"):
                ult[d["id"]] = d
    logs = collections.defaultdict(list)
    for base in dirs:
        for arq in glob.glob(os.path.join(base, "**", "*rn-*.log"), recursive=True):
            m = re.search(r"(rn-[0-9a-f]{8})", os.path.basename(arq))
            if m:
                logs[m.group(1)].append(arq)
    print("criada_em\texecucao\testado\terro\tparada\tleituras_tipo_nao_xhr\tdivisores_rede\tlogin_completo\tetapas")
    for i, d in sorted(ult.items(), key=lambda x: x[1].get("criada_em") or ""):
        k = i[:11]
        et, parada, tnx, div, completo = [], "-", 0, 0, 0
        if k in logs:
            with open(max(logs[k], key=os.path.getsize), encoding="utf-8", errors="replace") as f:
                for linha in f:
                    m = re.match(r"etapa ([a-z_]+) [0-9.]+s (\w+)", linha)
                    if m:
                        et.append(m.group(1) + ":" + ("ok" if m.group(2) == "ok" else "x"))
                    m = re.match(r"etapa_interrompida (\S+) (.*)", linha)
                    if m:
                        motivo = re.sub(r"[^a-z_ ]", "", m.group(2).lower().replace("runtimeerror ", ""))
                        parada = m.group(1) + " " + motivo[:60]
                    tnx += "estado=tipo_nao_xhr" in linha
                    div = div or "divisores=" in linha
                    completo = completo or "office365=executada" in linha
        print("\t".join([(d.get("criada_em") or "")[:19], k, d.get("estado") or "", d.get("erro") or "-", parada,
                         str(tnx), str(int(div)), str(int(completo)), " ".join(et)]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
