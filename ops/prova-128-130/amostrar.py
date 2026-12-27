"""Consumo do executor e do servidor durante a prova, a cada 2 s. Só leitura de cgroup e /proc. Uso: amostrar.py <id do contêiner> <saída> <segundos>"""
import sys
import time

cid, saida, limite = sys.argv[1], sys.argv[2], int(sys.argv[3])
CG = f"/sys/fs/cgroup/system.slice/docker-{cid}.scope/"


def cpu():
    return int(open(CG + "cpu.stat").readline().split()[1])


def host():
    return [int(x) for x in open("/proc/stat").readline().split()[1:9]]


fim = time.time() + limite
a, h, t = cpu(), host(), time.time()
with open(saida, "a", buffering=1) as f:
    f.write("epoch\tcpu_executor\tcpu_servidor_pct\troubo_pct\tmem_executor_mib\tanon_mib\tmem_livre_mib\tcarga1\n")
    while time.time() < fim:
        time.sleep(2)
        b, g, u = cpu(), host(), time.time()
        d = [y - x for x, y in zip(h, g)]
        total = sum(d) or 1
        anon = next(int(x.split()[1]) for x in open(CG + "memory.stat") if x.startswith("anon "))
        livre = next(int(x.split()[1]) for x in open("/proc/meminfo") if x.startswith("MemAvailable"))
        f.write(f"{u:.0f}\t{(b - a) / 1e6 / (u - t):.2f}\t{100 * (total - d[3] - d[4]) / total:.0f}\t{100 * d[7] / total:.1f}\t"
                f"{int(open(CG + 'memory.current').read()) / 2**20:.0f}\t{anon / 2**20:.0f}\t{livre / 1024:.0f}\t{open('/proc/loadavg').read().split()[0]}\n")
        a, h, t = b, g, u
