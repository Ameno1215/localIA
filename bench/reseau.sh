#!/usr/bin/env bash
# Phase 0 — référence nœuds et réseau (grappe Spark). À lancer depuis une machine qui joint
# tous les nœuds en ssh SANS MOT DE PASSE (clé), y compris elle-même : le script ne demande jamais de mot de
# passe ; il vérifie l'accès au départ et donne les commandes ssh-copy-id à lancer s'il manque.
#
#   NOEUDS="spark1 spark2 spark3 spark4" IB_DEV=rocep1s0f1 IFACE=enp1s0f1np1 \
#   NCCL_TESTS=/opt/nccl-tests/build ./bench/reseau.sh
#
# Duo (SPARK-DUO.md) : compte@IP du câble de chaque Spark, pour que ssh, ib_write_bw et mpirun passent par le câble :
#   NOEUDS="admin_spark4c7c@192.168.100.10 admin_spark19e5@192.168.100.11" IB_DEV=rocep1s0f0 IFACE=enp1s0f0np0 \
#   NCCL_HCA=rocep1s0f0,roceP2p1s0f0 ./bench/reseau.sh
#
# Mesure : relevé thermique/fréquence de chaque nœud, bande passante RoCE de chaque paire
# (ib_write_bw, paquet perftest), bande passante bus NCCL all_reduce sur 2 puis tous les nœuds
# (3 essais chacun, écart < 5 % attendu), et compteurs avant/après : drop/discard (pertes, 0 attendu)
# et pause (contrôle de flux RoCE, normal en charge : relevé pour information).
# Seuils de débit (0 = pas de seuil) : IB_MIN_GBITS par paire, NCCL_MIN_GO_S (bus bandwidth, chaque essai).
# Un NCCL retombé en TCP (NET/Socket) reste stable mais lent : sans seuil, il passerait.
# Lancer la stack ARRÊTÉE (vLLM occupe la mémoire GPU et le câble) : la campagne s'en charge.
# Résultat : bench/resultats/reseau-<date>.json, lu par « python3 -m bench rapport ».
#
#   --verifier : vérifie seulement l'accès ssh et les outils sur chaque nœud (rien n'est mesuré).
#   MPI_EXTRA : options ajoutées à mpirun.
#   NCCL_LANCEUR : commande placée devant le test sur chaque nœud (ex. « taskset -c 10-19 » pour le fixer sur des cœurs).
#   NCCL_TEST : binaire de nccl-tests joué (défaut all_reduce_perf ; all_gather_perf pour comparer aux mesures publiées).
#   DELAI_ESSAI_S : durée max d'un essai NCCL ou ib_write_bw (défaut 300 s) ; au-delà, l'essai est tué et noté
#   en échec. Les journaux NCCL (NCCL_DEBUG=INFO) disent s'il passe en RDMA (NET/IB) ou en TCP (NET/Socket).
#   MPI ne sert qu'à lancer les processus : il est cantonné à IFACE (pas les réseaux Docker ni celui de l'équipe).
set -euo pipefail
VERIFIER=0
[[ ${1:-} == --verifier ]] && VERIFIER=1
cd "$(dirname "$0")/.."

ENTREES=(${NOEUDS:-spark1 spark2 spark3 spark4})
IB_DEV=${IB_DEV:?IB_DEV requis (ex. rocep1s0f1, voir ibv_devices)}
IFACE=${IFACE:?IFACE requis (interface RoCE, ex. enp1s0f1np1)}
NCCL_TESTS=${NCCL_TESTS:-/opt/nccl-tests/build}
# Test NCCL joué : all_reduce_perf (ce que fait vLLM en TP2) ; all_gather_perf pour comparer aux mesures publiées
NCCL_TEST=${NCCL_TEST:-all_reduce_perf}
# NCCL compilé à part (pas de libnccl2 du système) : sa bibliothèque est ajoutée à LD_LIBRARY_PATH, transmis
# à mpirun pour tous les nœuds (même chemin partout).
NCCL_HOME=${NCCL_HOME:-/opt/nccl/build}
if [[ -d $NCCL_HOME/lib ]]; then export LD_LIBRARY_PATH="$NCCL_HOME/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"; fi
ESSAIS=${ESSAIS:-3}
DELAI_ESSAI_S=${DELAI_ESSAI_S:-300}
# Plus grand message de all_reduce_perf : le débit plafonne bien avant 1 Go, et de très gros tampons peuvent
# saturer la mémoire unifiée du GB10 (nœuds figés signalés avec 16 Go), surtout si vLLM est chargé.
NCCL_TAILLE_MAX=${NCCL_TAILLE_MAX:-1G}
IB_MIN_GBITS=${IB_MIN_GBITS:-0}
NCCL_MIN_GO_S=${NCCL_MIN_GO_S:-0}
NCCL_HCA=${NCCL_HCA:-$IB_DEV}   # cartes RDMA utilisées par NCCL (les deux moitiés du port en duo)
SORTIE=${BENCH_RESULTATS:-bench/resultats}
mkdir -p "$SORTIE"
TMP=$(mktemp -d)
# Fin normale, erreur ou Ctrl+C : on tue les tests restés en vie sur les nœuds (sinon ils gardent GPU et câble)
nettoyer() {
  for n in "${NOEUDS[@]:-}"; do
    [[ -n $n ]] && s "$n" "pkill -f '[a]ll_[a-z]*_perf'; pkill -f '[i]b_write_bw'" > /dev/null 2>&1 || true
  done
  rm -rf "$TMP"
}
trap nettoyer EXIT
trap 'echo; echo "Interrompu : arrêt des tests sur les nœuds…"; exit 130' INT TERM

# Comptes : « compte@hôte » dans NOEUDS. Config ssh dédiée : jamais de mot de passe (BatchMode), clé d'hôte
# acceptée à la première connexion, puis la config de l'utilisateur. Sert aussi à mpirun.
SSHCFG="$TMP/ssh_config"
NOEUDS=()
for e in "${ENTREES[@]}"; do
  h=${e#*@}
  NOEUDS+=("$h")
  [[ $e == *@* ]] && printf 'Host %s\n  User %s\n' "$h" "${e%%@*}" >> "$SSHCFG"
done
printf 'Host *\n  BatchMode yes\n  ConnectTimeout 10\n  StrictHostKeyChecking accept-new\nMatch all\n  Include ~/.ssh/config\n' >> "$SSHCFG"
s() { ssh -F "$SSHCFG" "$@"; }

echo "== Accès ssh sans mot de passe"
manque=()
for e in "${ENTREES[@]}"; do
  if s "${e#*@}" true 2>/dev/null; then echo "  $e : ok"; else echo "  $e : REFUSÉ"; manque+=("$e"); fi
done
if (( ${#manque[@]} )); then
  echo
  echo "Accès ssh par clé impossible. Depuis cette machine, une fois (le mot de passe est demandé cette fois-là) :"
  [[ -f ~/.ssh/id_ed25519.pub || -f ~/.ssh/id_rsa.pub ]] || echo "  ssh-keygen -t ed25519 -N ''"
  for e in "${manque[@]}"; do echo "  ssh-copy-id $e"; done
  echo "Puis relance la phase 0."
  exit 2
fi

echo "== Outils"
manque=()
command -v mpirun > /dev/null || manque+=("mpirun (Open MPI) sur cette machine")
for n in "${NOEUDS[@]}"; do
  for outil in ib_write_bw ethtool mpirun; do
    s "$n" "command -v $outil" > /dev/null 2>&1 || manque+=("$outil sur $n")
  done
  s "$n" "test -x $NCCL_TESTS/$NCCL_TEST" 2>/dev/null || manque+=("$NCCL_TESTS/$NCCL_TEST sur $n")
done
if (( ${#manque[@]} )); then
  echo "  Manquant :"
  printf '    - %s\n' "${manque[@]}"
  echo
  echo "  Sur chaque Spark : sudo apt install perftest ethtool openmpi-bin libopenmpi-dev"
  echo "  puis nccl-tests compilé avec MPI, au MÊME chemin sur tous les nœuds (NCCL_TESTS, défaut /opt/nccl-tests/build)."
  echo "  Détail : bench/README.md, phase 0."
  exit 3
fi
echo "  ok : ib_write_bw, ethtool, mpirun, $NCCL_TEST sur ${NOEUDS[*]}"
(( VERIFIER )) && exit 0

compteurs() {  # somme des compteurs de l'interface RoCE d'un nœud dont le nom correspond à $2
  { s "$1" "ethtool -S $IFACE" 2>/dev/null || true; } | { grep -Ei "$2" || true; } | awk -F: '{s+=$2} END {print s+0}'
}
releve_compteurs() {  # $1 = avant | apres
  for n in "${NOEUDS[@]}"; do
    compteurs "$n" 'drop|discard' > "$TMP/$1-$n"
    compteurs "$n" 'pause' > "$TMP/$1-pause-$n"
  done
}

echo "== Relevé des nœuds"
for n in "${NOEUDS[@]}"; do
  s "$n" python3 - --une-fois < bench/sonde_noeud.py > "$TMP/sonde-$n.json" || echo '{}' > "$TMP/sonde-$n.json"
  echo "  $n : $(cat "$TMP/sonde-$n.json")"
done
releve_compteurs avant

echo "== Bande passante RoCE par paire (ib_write_bw)"
: > "$TMP/paires"
for ((i = 0; i < ${#NOEUDS[@]}; i++)); do
  for ((j = i + 1; j < ${#NOEUDS[@]}; j++)); do
    a=${NOEUDS[$i]} b=${NOEUDS[$j]}
    timeout "$DELAI_ESSAI_S" ssh -F "$SSHCFG" "$a" "ib_write_bw -d $IB_DEV --report_gbits" > /dev/null 2>&1 &
    serveur=$!
    sleep 2
    bw=$(timeout "$DELAI_ESSAI_S" ssh -F "$SSHCFG" "$b" "ib_write_bw -d $IB_DEV --report_gbits $a" 2>/dev/null \
      | awk '$1 ~ /^[0-9]+$/ && NF >= 4 {v=$4} END {print v+0}') || true
    s "$a" "pkill -f '[i]b_write_bw'" > /dev/null 2>&1 || true
    wait $serveur || true
    echo "  $a ↔ $b : ${bw} Gb/s"
    echo "$a $b $bw" >> "$TMP/paires"
  done
done

echo "== NCCL $NCCL_TEST"
DATE=$(date +%Y%m%d-%H%M%S)
: > "$TMP/transports"
: > "$TMP/nccl"
for nb in $(printf '%s\n' 2 ${#NOEUDS[@]} | sort -un); do   # 2 nœuds, puis tous (une fois en duo)
  hotes=$(IFS=,; echo "${NOEUDS[*]:0:$nb}")
  for ((e = 1; e <= ESSAIS; e++)); do
    journal="$SORTIE/reseau-nccl-$DATE-$nb-noeuds-essai-$e.log"
    # shellcheck disable=SC2086
    echo "  $nb nœuds, essai $e (au plus $DELAI_ESSAI_S s)…"
    code=0
    echo "# NCCL_TEST=$NCCL_TEST NCCL_LANCEUR=${NCCL_LANCEUR:-} MPI_EXTRA=${MPI_EXTRA:-} NCCL_HCA=$NCCL_HCA IFACE=$IFACE taille max $NCCL_TAILLE_MAX" > "$journal"
    timeout --kill-after=30 "$DELAI_ESSAI_S" \
      mpirun -np "$nb" -H "$hotes" --mca plm_rsh_agent "ssh -F $SSHCFG" \
      --mca pml ob1 --mca btl tcp,self --mca btl_tcp_if_include "$IFACE" --mca oob_tcp_if_include "$IFACE" \
      -x NCCL_IB_HCA="$NCCL_HCA" -x NCCL_SOCKET_IFNAME="$IFACE" -x NCCL_IB_GID_INDEX="${NCCL_GID_INDEX:-3}" \
      -x NCCL_DEBUG="${NCCL_DEBUG:-INFO}" -x NCCL_DEBUG_SUBSYS="${NCCL_DEBUG_SUBSYS:-INIT,NET,ENV}" \
      ${LD_LIBRARY_PATH:+-x LD_LIBRARY_PATH} ${MPI_EXTRA:-} \
      ${NCCL_LANCEUR:-} "$NCCL_TESTS/$NCCL_TEST" -b 8 -e "$NCCL_TAILLE_MAX" -f 2 -g 1 >> "$journal" 2>&1 || code=$?
    for n in "${NOEUDS[@]:0:$nb}"; do s "$n" "pkill -f '[a]ll_[a-z]*_perf'" > /dev/null 2>&1 || true; done
    # Tableau de all_reduce_perf : taille, count, type, redop, root, puis (hors place) temps µs, algbw, busbw…
    # Le débit utile est celui des gros messages (la ligne « Avg bus bandwidth » moyenne TOUTES les tailles,
    # dont les minuscules à ~0 Go/s) ; la latence des petits messages est ce que paie vLLM à chaque token.
    read -r bus lat moy < <(awk '
      /Avg bus bandwidth/ {split($0, m, ":"); gsub(/ /, "", m[2]); moy = m[2]}
      $1 ~ /^[0-9]+$/ && NF >= 12 && $3 ~ /^(float|half|bfloat16|double|u?int(8|32|64)|fp8_e4m3|fp8_e5m2)$/ \
        && $6 ~ /^[0-9.]+$/ && $8 ~ /^[0-9.]+$/ {if (lat == "") lat = $6; bus = $8}
      END {print (bus == "" ? "-" : bus), (lat == "" ? "-" : lat), (moy == "" ? "-" : moy)}' "$journal")
    [[ $bus == - ]] && bus=""   # aucune ligne du tableau lisible (essai tué, ou journal NCCL mêlé au tableau)
    transport=$(grep -oE 'NET/(IB|Socket)' "$journal" | sort | uniq -c | sort -rn | awk 'NR==1 {print $2}')
    (( code == 124 || code == 137 )) && echo "    ⚠ délai de $DELAI_ESSAI_S s dépassé : essai tué"
    echo "  $nb nœuds, essai $e : ${bus:-échec} Go/s (gros messages), latence ${lat} µs (8 octets), transport ${transport:-inconnu}"
    echo "$nb $e ${transport:-inconnu}" >> "$TMP/transports"
    if [[ -z $bus ]]; then
      echo "    sortie de mpirun ($journal) :"
      tail -15 "$journal" | sed 's/^/    | /'
      [[ ${NCCL_DEBUG_SUBSYS:-} =~ (GRAPH|TUNING|COLL|ALL) ]] && \
        echo "    (NCCL_DEBUG_SUBSYS=$NCCL_DEBUG_SUBSYS écrit au milieu du tableau : garder ces sous-systèmes pour un essai de diagnostic, pas pour la mesure)"
    fi
    echo "$nb $e ${bus:-0} ${lat} ${moy}" >> "$TMP/nccl"
  done
done

echo "== Compteurs après les essais"
releve_compteurs apres
for n in "${NOEUDS[@]}"; do
  echo "  $n : pertes (drop/discard) +$(( $(cat "$TMP/apres-$n") - $(cat "$TMP/avant-$n") )), " \
       "pause +$(( $(cat "$TMP/apres-pause-$n") - $(cat "$TMP/avant-pause-$n") ))"
done

python3 - "$TMP" "$SORTIE" "$IB_MIN_GBITS" "$NCCL_MIN_GO_S" "${NOEUDS[@]}" <<'EOF'
import json, sys, time
from pathlib import Path
tmp, sortie = Path(sys.argv[1]), Path(sys.argv[2])
ib_min, nccl_min, noeuds = float(sys.argv[3]), float(sys.argv[4]), sys.argv[5:]
paires = [dict(zip(("a", "b", "gbits"), l.split())) for l in (tmp / "paires").read_text().split("\n") if l]
for p in paires: p["gbits"] = float(p["gbits"])
nccl, latences = {}, {}
for l in (tmp / "nccl").read_text().split("\n"):
    if l:
        nb, _, bus, lat, moy = (l.split() + ["-", "-", "-"])[:5]
        nccl.setdefault(nb, []).append(float(bus) if bus not in ("", "-") else 0.0)
        if lat not in ("", "-"):
            latences.setdefault(nb, []).append(float(lat))
ecarts = {nb: (max(v) - min(v)) / max(v) if max(v) else 1.0 for nb, v in nccl.items()}
delta = lambda q, n: int((tmp / f"apres-{q}{n}").read_text()) - int((tmp / f"avant-{q}{n}").read_text())
pertes = {n: delta("", n) for n in noeuds}
pauses = {n: delta("pause-", n) for n in noeuds}
transports = sorted({l.split()[2] for l in (tmp / "transports").read_text().split("\n") if l}) \
    if (tmp / "transports").exists() else []
sondes = {n: json.loads((tmp / f"sonde-{n}.json").read_text() or "{}") for n in noeuds}
r = {"phase": "reseau", "date": time.strftime("%Y-%m-%d %H:%M:%S"), "paires": paires, "nccl_bus_go_s": nccl,
     "ecart_max": round(max(ecarts.values()), 4) if ecarts else None, "pertes": pertes, "pauses": pauses,
     "seuils": {"ib_min_gbits": ib_min, "nccl_min_go_s": nccl_min}, "transports_nccl": transports,
     "nccl_latence_8o_us": latences, "sondes": sondes}
nccl_min_mesure = min((min(v) for v in nccl.values()), default=0.0)
r["controles"] = {
    "nccl_stable": bool(nccl) and r["ecart_max"] < 0.05,
    "nccl_debit": bool(nccl) and nccl_min_mesure > 0 and nccl_min_mesure >= nccl_min,
    "ib_debit": bool(paires) and all(p["gbits"] > 0 and p["gbits"] >= ib_min for p in paires),
    "zero_perte": not any(pertes.values()),
    "nccl_rdma": transports == ["NET/IB"],
}
r["reussi"] = all(r["controles"].values())
f = sortie / f"reseau-{time.strftime('%Y%m%d-%H%M%S')}.json"
f.write_text(json.dumps(r, ensure_ascii=False, indent=2))
for nom, ok in r["controles"].items():
    print(f"  {'✅' if ok else '❌'} {nom}")
lat_max = max((max(v) for v in latences.values()), default=None)
print(f"\n{'✅' if r['reussi'] else '❌'} NCCL min {nccl_min_mesure} Go/s (gros messages, seuil {nccl_min}), latence 8 o ≤ {lat_max} µs, écart max {r['ecart_max']}, "
      f"ib_write_bw {[p['gbits'] for p in paires]} Gb/s (seuil {ib_min}), pertes {pertes}, pauses {pauses}\n→ Résultats : {f}")
sys.exit(0 if r["reussi"] else 1)
EOF
