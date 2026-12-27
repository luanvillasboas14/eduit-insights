import multiprocessing as m, time
def f():
    while True:
        t=time.perf_counter()
        while time.perf_counter()-t<.045: pass   # 4 processos a 45% = 1,8 de 4 CPUs (35% uso + ~10% roubo)
        time.sleep(.055)
for _ in range(4): m.Process(target=f).start()
