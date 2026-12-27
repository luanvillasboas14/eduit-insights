# Prova única do #128 + #130 (18842ad). Variáveis comuns; não contém segredos.
N=prova-cand130; C=banco_siaa-executor-linux-executor-1; A=banco_eduit_insights-session-api-1
P=/root/$N; R=/var/lib/siaa-retencao/$N; IMG=$(docker inspect -f '{{.Image}}' $C)
IMG_ESPERADA=${IMG_ESPERADA:-313671c5b3b0}; UMA_THREAD=${UMA_THREAD:-}   # 1 só com o pacote que inclui o #110
