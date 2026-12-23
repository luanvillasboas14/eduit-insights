"""Simulação offline dos prazos da abertura (proposta; nada aqui altera produção).

Componentes medidos (logs de produção, segundos):
- login local até o retorno ao Windows App: 29 (23/12; inclui a espera da janela do TOTP).
- recurso -> login concluído: 112 (Renovar de 23/12: login do recurso a 8,8 s, login a 120,7 s).
- coleta + publicação dos dois módulos: 302 (21/12, normal) e 357 (23/12, lenta).
  Acadêmico publicado depois de 160 (normal) e 167 (lenta) do início da coleta.
- reconexão (#118): 3 (reconhecer) + 0..15 (diálogo sair) + 7 (abrindo porta + login do recurso).

Prazos: login, prova, renovador (prazo duro) e API (início + PRAZO_S + FOLGA_PRAZO_S).
Depois do prazo duro do renovador: SIGINT 8 + SIGTERM 4 + SIGKILL 2 = 14 s.
"""

from __future__ import annotations

CONFIGS = {
    "A atual": (180, 480, 510, 600),
    "B": (180, 540, 570, 600),
    "C Codex": (300, 660, 720, 780),
}
LOCAL, RECURSO = 29, 112
COLETA = {"normal": (302, 160), "lenta": (357, 167)}
RECONEXAO = {"sem": 0, "tipica": 10, "pior": 25}
VM = (0, 30, 60, 120, 180, 240)
ENCERRAMENTO = 14
SONDAGEM = 30
ESPERAS = (300, 900)  # API: depois da 1ª e da 2ª execução (a partir do fim)


def simular(cfg, vm, rec, coleta):
    login_max, prova, renov, api = cfg
    total_coleta, academico = COLETA[coleta]
    login = LOCAL + vm + RECONEXAO[rec] + RECURSO
    if login > login_max:
        return "login_excede", login, None, None
    fim = login + total_coleta
    if fim <= prova:
        return "dois_modulos", login, fim, prova - fim
    if login + academico <= prova:
        return "so_academico", login, prova, 0
    return "nenhum", login, prova, 0


def tentativas_na_hora(duracao, limite=3):
    """Início 07:30 + sondagem; cada tentativa dura ``duracao``; esperas da API entre elas."""
    t, n, linhas = SONDAGEM, 0, []
    for i in range(limite):
        if t + duracao > 3600:
            break
        linhas.append((t, t + duracao))
        n += 1
        if i < len(ESPERAS):
            t = t + duracao + ESPERAS[i] + SONDAGEM
    return n, linhas


def mmss(s):
    return f"07:{30 + int(s) // 60:02d}:{int(s) % 60:02d}" if s < 1800 else f"08:{int(s - 1800) // 60:02d}:{int(s) % 60:02d}"


def main():
    print("Margens fixas por configuração")
    for nome, (login, prova, renov, api) in CONFIGS.items():
        print(f"  {nome:8s} login={login} prova={prova} renovador={renov} api={api} | "
              f"renovador-prova={renov - prova}s  api-(renovador+encerramento)={api - renov - ENCERRAMENTO}s")
    print()
    print("Cenários (login, fim) -> resultado")
    for coleta in COLETA:
        for rec in RECONEXAO:
            linha = []
            for nome, cfg in CONFIGS.items():
                res = [simular(cfg, vm, rec, coleta) for vm in VM]
                linha.append(f"{nome}: " + " ".join(f"vm{vm}={r[0][:5]}" for vm, r in zip(VM, res)))
            print(f"  coleta={coleta:6s} reconexao={rec:6s} | " + " | ".join(linha))
    print()
    print("Detalhe: login e folga da prova (coleta lenta, reconexão típica)")
    for nome, cfg in CONFIGS.items():
        for vm in VM:
            r = simular(cfg, vm, "tipica", "lenta")
            print(f"  {nome:8s} vm={vm:3d}s login={r[1]:3d}s/{cfg[0]} resultado={r[0]:12s} folga={r[3]}")
    print()
    print("Tentativas automáticas entre 07:30 e 08:30 (limite do episódio 3; reavaliado na abertura: 2)")
    for nome, (login, prova, renov, api) in CONFIGS.items():
        for rotulo, dur in (("prazo cheio", renov + ENCERRAMENTO), ("falha rápida 60 s", 60)):
            n, linhas = tentativas_na_hora(dur)
            print(f"  {nome:8s} {rotulo:18s} cabem={n}: " + ", ".join(f"{mmss(a)}-{mmss(b)}" for a, b in linhas))


if __name__ == "__main__":
    main()
