#!/usr/bin/env bash
# Spark 1 (tête du cluster) : lance vLLM sur les deux GPU (tenseurs répartis sur les deux Spark).
# Appelé par docker-compose.spark-duo.yml ; reçoit en arguments la commande « vllm serve » habituelle.
#
# DUO_BACKEND choisit comment vLLM pilote le GPU du Spark 2 :
#   ray (défaut, validé le 09/11/2026) : cluster Ray, le Spark 2 prête son GPU (worker.sh lance « ray start »)
#   mp  : multi-nœud sans Ray (« --nnodes 2 »), le défaut de eugr/spark-vllm-docker, sur lequel s'appuient les
#         guides NVIDIA multi-Spark. Moins de couches entre les deux GPU. Le Spark 2 lance alors son propre
#         « vllm serve --headless » avec les mêmes arguments (worker.sh). À essayer : SPARK-DUO.md, section 11.
set -euo pipefail
: "${DUO_IP_TETE:?DUO_IP_TETE manquant dans .env}"
BACKEND="${DUO_BACKEND:-ray}"

if [ "$BACKEND" = "mp" ]; then
  echo "Mode sans Ray : vLLM attend le Spark 2 sur $DUO_IP_TETE:${DUO_MASTER_PORT:-29501} (son conteneur ray-worker, DUO_BACKEND=mp)."
  exec vllm serve "$@" --tensor-parallel-size 2 --distributed-executor-backend mp \
    --nnodes 2 --node-rank 0 --master-addr "$DUO_IP_TETE" --master-port "${DUO_MASTER_PORT:-29501}"
fi
[ "$BACKEND" = "ray" ] || { echo "ERREUR : DUO_BACKEND=$BACKEND inconnu (ray ou mp)." >&2; sleep 60; exit 1; }

# Ray n'est pas dans toutes les images vLLM (absent de l'image officielle vllm/vllm-openai)
command -v ray >/dev/null || { echo "ERREUR : Ray absent de l'image ${VLLM_IMAGE:-vLLM}. Le duo a besoin d'une image avec Ray (ex. eugr/spark-vllm) : changer VLLM_IMAGE dans le .env des deux Spark." >&2; sleep 60; exit 1; }

ray start --head --node-ip-address="$DUO_IP_TETE" --port="${DUO_RAY_PORT:-6379}" \
  --include-dashboard=false --disable-usage-stats

# Sans le Spark 2, vLLM attendrait indéfiniment un 2e GPU : on l'attend ici, avec un message clair
until python3 -c 'import ray, sys; ray.init(address="auto", logging_level="ERROR"); sys.exit(0 if ray.cluster_resources().get("GPU", 0) >= 2 else 1)' 2>/dev/null; do
  echo "Attente du Spark 2 (ray-worker sur $DUO_IP_TETE:${DUO_RAY_PORT:-6379})…"
  sleep 10
done
echo "Cluster prêt : 2 GPU. Démarrage de vLLM (tenseurs répartis sur les deux Spark)."

exec vllm serve "$@" --tensor-parallel-size 2 --distributed-executor-backend ray
