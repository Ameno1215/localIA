#!/usr/bin/env bash
# Spark 2 : prête son GPU au vLLM du Spark 1. Rien d'autre ne tourne ici.
# Si le Spark 1 n'est pas prêt (ou redémarre), le conteneur s'arrête et Docker le relance.
#   DUO_BACKEND=ray (défaut) : rejoint le cluster Ray du Spark 1 ; les arguments reçus sont ignorés.
#   DUO_BACKEND=mp           : lance « vllm serve --headless » avec les mêmes arguments que la tête (voir tete.sh).
set -euo pipefail
: "${DUO_IP_TETE:?DUO_IP_TETE manquant dans .env}"
: "${DUO_IP_WORKER:?DUO_IP_WORKER manquant dans .env}"
BACKEND="${DUO_BACKEND:-ray}"

if [ "$BACKEND" = "mp" ]; then
  echo "Mode sans Ray : connexion à la tête $DUO_IP_TETE:${DUO_MASTER_PORT:-29501}."
  exec vllm serve "$@" --tensor-parallel-size 2 --distributed-executor-backend mp \
    --nnodes 2 --node-rank 1 --master-addr "$DUO_IP_TETE" --master-port "${DUO_MASTER_PORT:-29501}" --headless
fi
[ "$BACKEND" = "ray" ] || { echo "ERREUR : DUO_BACKEND=$BACKEND inconnu (ray ou mp)." >&2; sleep 60; exit 1; }

# Ray n'est pas dans toutes les images vLLM (absent de l'image officielle vllm/vllm-openai)
command -v ray >/dev/null || { echo "ERREUR : Ray absent de l'image ${VLLM_IMAGE:-vLLM}. Le duo a besoin d'une image avec Ray (ex. eugr/spark-vllm) : changer VLLM_IMAGE dans le .env des deux Spark." >&2; sleep 60; exit 1; }

exec ray start --address="$DUO_IP_TETE:${DUO_RAY_PORT:-6379}" --node-ip-address="$DUO_IP_WORKER" \
  --disable-usage-stats --block
