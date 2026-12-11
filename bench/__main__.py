"""Point d'entrée : python3 -m bench <commande> [options]   (depuis la racine du dépôt)

Commandes (dans l'ordre du plan de test) :
  calibrer   mesure le ratio mots → tokens du modèle (à faire une fois par modèle)
  demarrage  sonde de démarrage : vLLM est-il parti en mode rapide ou lent ? (1 client, 3 min)
  capacite   phase 1 : montée en charge de chaque modèle, en direct sur vLLM
  charge     phase 2 : charge mixte réaliste à travers LiteLLM (et phase 4 avec --endurance)
  rag        phase 3 : latences embeddings / rerank / recherche et rappel@5
  thermique  phase 4 : analyse des relevés de bench/sonde_noeud.py
  pannes     phase 5 : pannes et reprise, durée d'impact mesurée
  limites    phase 6 : prompts trop longs, clé gourmande, max_tokens absent, appels d'outils
  qualite    phase 7 : tickets internes résolus par OpenCode, questions vision
  rapport    tableau go / no-go à partir des derniers résultats
  campagne   phases 0 à 6 à la suite en une commande, puis le rapport (--rapide : essai à blanc)
  journaux   copie les journaux de la dernière heure (vLLM, LiteLLM, Spark 2…) dans resultats/journaux/
La phase 0 (réseau) est le script bench/reseau.sh.

À la fin des phases capacite, charge, rag, pannes et limites, les journaux de la période (vLLM, LiteLLM, Spark 2…)
sont copiés dans resultats/journaux/ si le profil a une section `journaux` (désactiver : --sans-journaux).
"""
import argparse
import importlib
import sys

from bench import journaux
from bench.commun import charger_config

COMMANDES = {
    "calibrer": "bench.calibrer",
    "demarrage": "bench.demarrage",
    "capacite": "bench.capacite",
    "charge": "bench.charge",
    "rag": "bench.rag",
    "thermique": "bench.thermique",
    "pannes": "bench.pannes",
    "limites": "bench.limites",
    "qualite": "bench.qualite",
    "rapport": "bench.rapport",
    "journaux": "bench.journaux",
    "campagne": "bench.campagne",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help") or sys.argv[1] not in COMMANDES:
        print(__doc__)
        sys.exit(0 if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help") else 2)
    nom = sys.argv[1]
    module = importlib.import_module(COMMANDES[nom])
    p = argparse.ArgumentParser(prog=f"python3 -m bench {nom}", description=module.__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--profil", help="profil de bench/config.toml (défaut : BENCH_PROFIL ou profil_defaut)")
    p.add_argument("--sans-journaux", action="store_true", help="ne pas collecter les journaux en fin de phase")
    module.options(p)
    args = p.parse_args(sys.argv[2:])
    if args.sans_journaux or nom not in journaux.PHASES:
        sys.exit(module.lancer(args) or 0)
    debut, code = journaux.debut_utc(), None
    try:
        code = module.lancer(args) or 0
    except KeyboardInterrupt:
        code = 130
        print("\nInterrompu.")
    finally:
        try:
            journaux.collecter(charger_config(args.profil), nom, debut, code)
        except (Exception, SystemExit) as e:          # la collecte ne doit jamais masquer le résultat de la phase
            print(f"⚠ collecte des journaux impossible : {e}")
    sys.exit(code)


if __name__ == "__main__":
    main()
