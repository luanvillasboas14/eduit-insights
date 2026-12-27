#!/bin/sh
# Gera o pacote direto do Git. Uso, na raiz do repositório: 0-gerar.sh <pasta de saída> <nome> <commit ou árvore>
P="$1/pacote-$2"; rm -rf "$P"; mkdir -p "$P/x"
git -c core.autocrlf=false archive --mtime=2026-12-27T00:00:00Z -o "$P/cand.tar" $3 mfa_totp_test src || exit 1
tar -xf "$P/cand.tar" -C "$P/x"; cd "$P/x"
find mfa_totp_test src -type f | LC_ALL=C sort | xargs sha256sum | sed 's# [ *]#  ./#' > ../manifesto.txt; cd - >/dev/null
echo "$2 arquivos $(wc -l < "$P/manifesto.txt") git $(git ls-tree -r --name-only $3 mfa_totp_test src | wc -l) tar $(sha256sum "$P/cand.tar" | cut -c1-16) manifesto $(sha256sum "$P/manifesto.txt" | cut -c1-16)"
