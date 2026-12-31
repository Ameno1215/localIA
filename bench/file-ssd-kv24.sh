#!/usr/bin/env bash
# File du 31/12/2026, à lancer sur le Spark 1 : attend la campagne et l'évaluation en cours (table PLE sur SSD, KV 12 Gio),
# puis passe à KV 24 Gio (redémarre vLLM et le ray-worker), refait la même campagne et lance IFEval. Fin vers minuit.
#   tmux new -d -s file-ssd-kv24 'bash bench/file-ssd-kv24.sh > ~/file-ssd-kv24.log 2>&1'
# Si KV 24 ne démarre pas : retour automatique au profil SSD 12 Gio, puis arrêt.
cd /data/ws/ia-locale-duo || exit 1
P=qwen3.8-flash-next-nvfp4-duo-ssd
dit() { echo "=== $(date '+%d/%m %H:%M:%S') $*"; }
en_cours() { pgrep -f '^[^ ]*python3[^ ]*( -u)? -m bench campagne' >/dev/null || tmux has-session -t =eval-ssd 2>/dev/null; }
sain() { [ "$(docker compose ps --format '{{.Health}}' vllm)" = healthy ]; }
passer() {  # change de profil, relance le Spark 2 puis le Spark 1, attend que vLLM réponde
  ./scripts/modeles.py utiliser "$1" --sans-redemarrer &&
  ssh -n -o BatchMode=yes admin_spark19e5@192.168.100.11 'cd ~/data/ws/ia-locale-duo && docker compose up -d --force-recreate ray-worker' &&
  docker compose up -d --force-recreate vllm && sleep 20 &&
  timeout 2400 ./scripts/modeles.py confirmer --sans-eval && sain
}
memoire() { free -h; ssh -n -o BatchMode=yes admin_spark19e5@192.168.100.11 free -h; }

dit "attente de la campagne SSD (KV 12) et de l'évaluation"; while en_cours; do sleep 30; done
dit "campagne et évaluation (KV 12) terminées"; memoire
sain || { dit "ARRÊT : vLLM n'est pas sain après la première campagne"; exit 1; }

dit "passage à KV 24 Gio"
if ! passer "$P-kv24"; then
  dit "ÉCHEC du profil KV 24, retour au profil SSD 12 Gio"; docker compose logs --tail 80 vllm
  passer "$P" && dit "retour au profil SSD 12 Gio : OK" || dit "RETOUR EN ÉCHEC : vLLM ne répond pas"
  exit 1
fi
docker compose logs vllm | grep -E 'Engram|PLE embedding|KV cache' | cut -c1-400 | tail -12; memoire
dit "campagne KV 24"; python3 -m bench campagne --protocole reference --phases 1-3,6; dit "campagne KV 24 : code $?"; memoire
sain || { dit "ARRÊT : vLLM n'est pas sain après la campagne KV 24"; exit 1; }
dit "IFEval"; ./scripts/bench-public.py lancer --preset complet --seulement consignes --max-tokens 131072 --note "table PLE sur SSD, KV 24 Gio"; dit "IFEval : code $?"
memoire; dit "FILE TERMINÉE"
