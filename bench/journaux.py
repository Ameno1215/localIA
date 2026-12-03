"""Collecte des journaux à la fin de chaque phase : ce que vLLM, LiteLLM et les nœuds ont écrit pendant l'essai.

Les commandes viennent du profil (section [profils.<nom>.journaux]) et tournent depuis la racine du dépôt.
`{debut}` y est remplacé par l'heure de début de la phase (UTC, RFC 3339), à passer à `docker compose logs --since`.
Chaque commande écrit un fichier dans resultats/journaux/<phase>-<date>/ ; une commande qui échoue n'arrête rien.

Les commandes du dépôt n'affichent aucun secret (les clés du .env sont masquées) : relire avant de transmettre.

À la main, par exemple après un problème :
  python3 -m bench journaux                         (dernière heure)
  python3 -m bench journaux --minutes 180 --phase incident
  python3 -m bench journaux --depuis 2026-11-30T14:50:00Z
"""
import json
import shlex
import subprocess
import time
from pathlib import Path

from bench.commun import DEPOT, charger_config, dossier_resultats

PHASES = ("capacite", "charge", "rag", "pannes", "limites")


def debut_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def collecter(cfg: dict, phase: str, debut: str, code_retour=None, force: bool = False) -> Path | None:
    j = cfg.get("journaux") or {}
    commandes = j.get("commandes") or {}
    if not commandes:
        if force:
            print(f"Le profil {cfg['nom_profil']} n'a pas de section [profils.{cfg['nom_profil']}.journaux.commandes].")
        return None
    if not force and phase not in j.get("phases", PHASES):
        return None
    if Path("/.dockerenv").exists():
        print("\n→ Journaux non collectés : la phase tourne dans un conteneur (phase 3). "
              "Relance la collecte sur l'hôte si besoin : python3 -m bench journaux --phase rag --depuis <heure UTC>")
        return None
    dossier = dossier_resultats() / "journaux" / f"{phase}-{time.strftime('%Y%m%d-%H%M%S')}"
    dossier.mkdir(parents=True, exist_ok=True)
    bilan = {"phase": phase, "profil": cfg["nom_profil"], "debut_utc": debut, "fin_utc": debut_utc(),
             "code_retour_phase": code_retour, "commandes": {}}
    print(f"\n→ Collecte des journaux ({len(commandes)} commandes)…", flush=True)
    for nom, modele in commandes.items():
        commande = modele.replace("{debut}", shlex.quote(debut))
        t0 = time.monotonic()
        try:
            p = subprocess.run(commande, shell=True, cwd=DEPOT, capture_output=True, text=True,
                               timeout=j.get("delai_s", 120), errors="replace")
            sortie, code = p.stdout + (f"\n--- stderr ---\n{p.stderr}" if p.stderr.strip() else ""), p.returncode
        except subprocess.TimeoutExpired as e:
            sortie, code = f"{e.stdout or ''}\n--- délai dépassé ---", None
        (dossier / f"{nom}.txt").write_text(f"$ {commande}\n\n{sortie}")
        bilan["commandes"][nom] = {"commande": commande, "code": code,
                                   "lignes": sortie.count("\n"), "duree_s": round(time.monotonic() - t0, 1)}
        etat = "ok" if code == 0 else f"code {code}"
        print(f"  {nom:<16} {etat:<10} {bilan['commandes'][nom]['lignes']} lignes", flush=True)
    (dossier / "bilan.json").write_text(json.dumps(bilan, indent=2, ensure_ascii=False))
    print(f"→ Journaux : {dossier}")
    return dossier


def options(p):
    p.add_argument("--minutes", type=float, default=60, help="période à collecter, en minutes (défaut : 60)")
    p.add_argument("--depuis", help="début de la période, UTC RFC 3339 (ex. 2026-11-30T14:50:00Z) ; remplace --minutes")
    p.add_argument("--phase", default="manuel", help="nom du dossier de sortie (défaut : manuel)")


def lancer(args):
    debut = args.depuis or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - args.minutes * 60))
    return 0 if collecter(charger_config(args.profil), args.phase, debut, force=True) else 1
