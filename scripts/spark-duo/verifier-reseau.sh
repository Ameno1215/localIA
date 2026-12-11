#!/usr/bin/env bash
# Vérifie le câble du duo sur CE Spark, d'après le guide NVIDIA « Connect multiple Sparks » (SPARK-DUO.md, section 3.6).
# À lancer sur chaque Spark, sur l'hôte (pas dans un conteneur) :
#   ./scripts/spark-duo/verifier-reseau.sh                                  # ce Spark seulement
#   ./scripts/spark-duo/verifier-reseau.sh 192.168.100.11 192.168.101.11    # + pings jumbo vers l'autre Spark (ses deux IP du câble)
# N'écrit rien : lecture seule, aucun sudo.
set -uo pipefail
ok()   { printf '  [OK]   %s\n' "$*"; }
ko()   { printf '  [KO]   %s\n' "$*"; ERREURS=$((ERREURS+1)); }
info() { printf '  [..]   %s\n' "$*"; }
ERREURS=0

echo "== Cartes RDMA et interfaces du câble (ibdev2netdev)"
command -v ibdev2netdev >/dev/null || { echo "ibdev2netdev absent (paquet mlnx / rdma-core) : lancer sur l'hôte du Spark." >&2; exit 1; }
mapfile -t UP < <(ibdev2netdev | awk '/\(Up\)/ {print $1" "$5}')
if [ "${#UP[@]}" -eq 2 ]; then ok "2 interfaces (Up) : les deux moitiés PCIe du port branché"
elif [ "${#UP[@]}" -eq 4 ]; then info "4 interfaces (Up) : deux câbles. Un seul suffit ; avec deux, les 4 interfaces doivent avoir une IP (guide NVIDIA)"
else ko "${#UP[@]} interface(s) (Up) au lieu de 2 : câble, port ou interface désactivée"; fi

for ligne in "${UP[@]}"; do
  hca=${ligne%% *}; dev=${ligne##* }
  echo "-- $hca ⇄ $dev"
  ip4=$(ip -4 -o addr show dev "$dev" 2>/dev/null | awk '{print $4}' | head -1)
  [ -n "$ip4" ] && ok "IP $ip4" || ko "aucune IPv4 sur $dev (netplan, section 3.3)"
  mtu=$(cat "/sys/class/net/$dev/mtu" 2>/dev/null)
  [ "$mtu" = 9000 ] && ok "MTU 9000" || ko "MTU $mtu (NVIDIA : 9000 pour deux Spark reliés en direct ; section 3.3)"
  if command -v ibv_devinfo >/dev/null; then
    amtu=$(ibv_devinfo -d "$hca" 2>/dev/null | awk '/active_mtu/ {print $2; exit}')
    [ "$amtu" = 4096 ] && ok "MTU RDMA (active_mtu) 4096" || ko "MTU RDMA (active_mtu) $amtu : 4096 attendu une fois l'interface à 9000"
    vitesse=$(ibv_devinfo -v -d "$hca" 2>/dev/null | awk -F: '/active_speed/ {gsub(/^ +/,"",$2); print $2; exit}')
    [ -n "$vitesse" ] && info "vitesse de lien RDMA : $vitesse"
  fi
  if command -v show_gids >/dev/null && [ -n "$ip4" ]; then
    gid=$(show_gids 2>/dev/null | awk -v d="$hca" -v ip="${ip4%/*}" '$1==d && $5==ip && $6=="v2" {print $3; exit}')
    attendu=${DUO_GID_INDEX:-3}
    if [ -z "$gid" ]; then ko "pas de GID RoCE v2 pour ${ip4%/*} (show_gids)"
    elif [ "$gid" = "$attendu" ]; then ok "GID RoCE v2 à l'index $gid (= DUO_GID_INDEX)"
    else ko "GID RoCE v2 à l'index $gid, mais DUO_GID_INDEX=$attendu : mettre DUO_GID_INDEX=$gid dans le .env des deux Spark"; fi
  fi
done

if [ "${#UP[@]}" -ge 2 ]; then
  s1=$(ip -4 -o addr show dev "${UP[0]##* }" | awk '{print $4}' | head -1)
  s2=$(ip -4 -o addr show dev "${UP[1]##* }" | awk '{print $4}' | head -1)
  if [ -n "$s1" ] && [ -n "$s2" ] && [ "${s1%.*}" = "${s2%.*}" ]; then
    ko "les deux moitiés sont sur le même sous-réseau (${s1%.*}.x) : NVIDIA et eugr demandent un sous-réseau par moitié"
  fi
fi

if [ $# -gt 0 ]; then
  echo "== Pings jumbo vers l'autre Spark (8972 octets, sans fragmentation)"
  for pair in "$@"; do
    if ping -c 3 -W 2 -M do -s 8972 "$pair" >/dev/null 2>&1; then ok "$pair : trames de 9000 passent"
    else ko "$pair : trames de 9000 refusées (MTU différent de l'autre côté ?)"; fi
  done
fi

echo "== Pare-feu"
if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  for ligne in "${UP[@]}"; do dev=${ligne##* }
    ufw status 2>/dev/null | grep -q "on $dev" && ok "ufw autorise $dev" || ko "ufw actif sans règle pour $dev (section 4)"
  done
  info "RoCE (RDMA) contourne le pare-feu du noyau : ufw ne ralentit pas NCCL, il ne peut que bloquer son démarrage (TCP)"
else info "ufw inactif ou illisible sans sudo (sudo ufw status)"; fi

echo
[ "$ERREURS" -eq 0 ] && echo "Aucun problème trouvé." || echo "$ERREURS problème(s). Corrections : SPARK-DUO.md, sections 3.3 et 3.6."
exit "$ERREURS"
