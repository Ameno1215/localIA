"""Campagne : les phases 0 à 6 à la suite, en une commande, puis le tableau go / no-go.

  python3 -m bench campagne                    phases 0 à 6 (≈ 15 h avec l'endurance de 8 h)
  python3 -m bench campagne --rapide           essai à blanc de toute la chaîne (≈ 1 h), paliers et durées réduits
  python3 -m bench campagne --phases 1-3,6     une partie seulement
  python3 -m bench campagne --endurance-heures 0   sans la phase 4
  python3 -m bench campagne --protocole reference --phases 0-3,6
                                               protocole de référence : sonde de démarrage, paliers longs

Chaque phase tourne dans son propre processus (journaux collectés comme d'habitude) ; une phase en échec
n'arrête pas les suivantes, sauf avec --arreter-sur-echec. Ctrl+C arrête la campagne et affiche le bilan.

Réglages dans [profils.<nom>.campagne] (voir config.toml) :
  - phase 0 : variables de bench/reseau.sh dans `reseau` ; sans elles, la phase est sautée. La pile est
    arrêtée avant (`arret_avant_reseau`) et relancée après (`relance_apres_reseau`), même en cas d'échec,
    puis la campagne attend que vLLM réponde (`attente_vllm_s`) avant la phase 1. --duo-allume : ne rien arrêter ;
  - phase 3 : `commande_rag` (dans le réseau Docker sur le Spark) ;
  - phase 4 : `endurance_heures`, `endurance_devs`, `sondes` (nœud → "" pour la machine locale, ou user@hôte) ;
  - phase 5 : seuls les scénarios qui ont une `commande` sont joués (campagne sans surveillance),
    sauf avec --pannes-manuelles ; en --rapide, seulement ceux de `pannes_rapides` s'il y en a ;
  - `args` et `args_rapide` : options ajoutées à chaque phase ;
  - `protocoles.<nom>` : un protocole nommé (--protocole <nom>), avec ses propres `args` par phase (ajoutés
    après les autres, ils l'emportent) et `sonde_demarrage = true` pour vérifier le mode de vLLM avant la
    phase 1 (bench/demarrage.py) : sous le seuil, vLLM est relancé (`relance_vllm`, puis attente comme après
    la phase 0) et la sonde refaite, `relances_max` fois au plus (défaut 2). Encore lent après : la campagne
    continue, mais le bilan et le JSON le signalent (⚠).
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

from bench import demarrage
from bench.commun import DEPOT, charger_config, dossier_resultats, requete, sauver

ORDRE = [0, 1, 2, 3, 4, 5, 6]
NOMS = {0: "réseau", 1: "capacité", 2: "charge", 3: "RAG", 4: "endurance", 5: "pannes", 6: "limites"}

ARGS = {"capacite": ["--continuer"], "charge": ["--creer-cles"]}
ARGS_RAPIDE = {
    "capacite": ["--niveaux", "1,2", "--duree", "30", "--longueurs", "4000", "--mode", "prefixe"],
    "charge": ["--paliers", "2", "--duree", "60"],
    "endurance": ["--fenetre", "120"],
    "limites": ["--tests", "trop-long,sans-max,outils"],
}


def options(p):
    p.add_argument("--phases", default="0-6", help="phases à jouer, ex. 0-6, 1-3,6 (défaut : 0-6)")
    p.add_argument("--rapide", action="store_true", help="essai à blanc : paliers et durées réduits")
    p.add_argument("--endurance-heures", type=float, help="durée de la phase 4 (0 = sautée ; défaut : config)")
    p.add_argument("--pannes-manuelles", action="store_true",
                   help="jouer aussi les pannes sans commande (il faut être devant le terminal)")
    p.add_argument("--arreter-sur-echec", action="store_true", help="s'arrêter à la première phase en échec")
    p.add_argument("--duo-allume", action="store_true",
                   help="phase 0 sans arrêter vLLM (mesures moins propres, mais pas de redémarrage)")
    p.add_argument("--protocole", help="protocole nommé de [profils.<nom>.campagne.protocoles], ex. reference")
    p.add_argument("--sonde-demarrage", action="store_true",
                   help="sonde de démarrage avant la phase 1, même hors protocole")


def lire_phases(texte: str) -> list[int]:
    out = set()
    for morceau in texte.split(","):
        if "-" in morceau:
            a, b = morceau.split("-")
            out.update(range(int(a), int(b) + 1))
        elif morceau.strip():
            out.add(int(morceau))
    inconnues = out - set(ORDRE)
    if inconnues:
        raise SystemExit(f"Phases inconnues : {sorted(inconnues)} (de 0 à 6)")
    return [p for p in ORDRE if p in out]


class Campagne:
    def __init__(self, cfg, args):
        self.cfg, self.args = cfg, args
        self.c = cfg.get("campagne", {})
        self.profil = cfg["nom_profil"]
        self.bilan = []
        self.sonde = None
        self.proto = {}
        if args.protocole:
            protocoles = self.c.get("protocoles", {})
            if args.protocole not in protocoles:
                raise SystemExit(f"Protocole inconnu : {args.protocole} (connus : {', '.join(protocoles) or 'aucun'})")
            self.proto = protocoles[args.protocole]

    def options_phase(self, phase: str) -> list[str]:
        args = list(self.c.get("args", {}).get(phase, ARGS.get(phase, [])))
        if self.args.rapide:
            args += self.c.get("args_rapide", {}).get(phase, ARGS_RAPIDE.get(phase, []))
        return args + list(self.proto.get("args", {}).get(phase, []))

    def bench(self, phase: str, *args) -> int:
        extra = ["--sans-journaux"] if self.args.sans_journaux else []
        return self.lancer([sys.executable, "-m", "bench", phase, "--profil", self.profil, *extra, *args])

    def lancer(self, commande, shell=False, env=None) -> int:
        affichage = commande if shell else " ".join(shlex.quote(c) for c in commande)
        print(f"$ {affichage}", flush=True)
        return subprocess.run(commande, shell=shell, cwd=DEPOT, env={**os.environ, **(env or {})}).returncode

    # ---- phases

    def phase_0(self):
        reseau = self.c.get("reseau")
        if not reseau:
            return None, "pas de section campagne.reseau dans le profil"
        code = None
        env = {k: str(v) for k, v in reseau.items()}
        print("Vérification de l'accès ssh et des outils, avant de toucher à la pile :")
        script = self.c.get("script_reseau", "bench/reseau.sh")
        verif = self.lancer(["bash", script, "--verifier"], env=env)
        if verif:
            return verif, "accès ssh ou outils manquants : pile laissée allumée"
        arret = [] if self.args.duo_allume else self.c.get("arret_avant_reseau", [])
        relance = [] if self.args.duo_allume else self.c.get("relance_apres_reseau", [])
        note = "pile arrêtée pendant la mesure" if arret else "pile allumée pendant la mesure"
        try:
            if arret:
                print("Arrêt de la pile pour mesurer le réseau seul :")
            for commande in arret:
                self.lancer(commande, shell=True)
            code = self.lancer(["bash", script], env=env)
        finally:
            for commande in relance:
                self.lancer(commande, shell=True)
            if relance and not self.attendre_vllm():
                note += " ; ⚠ vLLM n'est pas revenu à temps"
                code = code if code else 1
        return code, note

    def attendre_vllm(self) -> bool:
        """Attend que chaque vLLM direct des rôles réponde sur /health (le duo met ~11 min à recharger)."""
        delai = self.c.get("attente_vllm_s", 1800)
        urls = sorted({r["direct"].rstrip("/") + "/health" for r in self.cfg.get("roles", {}).values()})
        print(f"Attente de vLLM ({', '.join(urls)}), {delai / 60:.0f} min au plus…", flush=True)
        t0, fin = time.time(), time.time() + delai
        while time.time() < fin:
            if all(requete("GET", u, timeout=5)[0] == 200 for u in urls):
                print(f"  vLLM prêt en {(time.time() - t0) / 60:.1f} min.", flush=True)
                return True
            time.sleep(15)
        print("  ⚠ vLLM ne répond toujours pas : les phases suivantes risquent d'échouer.")
        return False

    def sonde_demarrage(self):
        """Mesure le mode de vLLM (bench/demarrage.py) ; s'il est lent, relance vLLM et recommence."""
        reg = demarrage.reglages(self.cfg)
        relance = self.c.get("relance_vllm", [])
        relances_max = int(self.proto.get("relances_max", self.c.get("relances_max", 2)))
        print(f"\n{'#' * 78}\n# Sonde de démarrage   ({time.strftime('%H:%M:%S')})\n{'#' * 78}", flush=True)
        t0, essais, res = time.time(), [], None
        for essai in range(relances_max + 1):
            if essai:
                print(f"vLLM en mode lent : relance {essai}/{relances_max}", flush=True)
                for commande in relance:
                    self.lancer(commande, shell=True)
                if not self.attendre_vllm():
                    break
            try:
                res = demarrage.mesurer(self.cfg, reg)
            except Exception as e:  # noqa: BLE001 — la sonde ne doit pas faire tomber la campagne
                print(f"  ⚠ sonde impossible : {e}")
                res = None
                break
            essais.append({k: res.get(k) for k in ("vitesse", "vitesse_p95", "ttft_p50_s", "itl_p99_ms",
                                                   "requetes_chaudes", "rapide")})
            if res["rapide"] or not relance:
                break
        rapide = bool(res and res["rapide"])
        relances = max(len(essais) - 1, 0)
        if res is None:
            etat, note = "échec (sonde)", "sonde impossible, campagne poursuivie"
        elif rapide:
            etat, note = "ok", f"{res['vitesse']} tok/s ≥ {reg['vitesse_min']}"
        else:
            etat = "lent"
            note = (f"⚠ vLLM toujours lent : {res['vitesse']} tok/s < {reg['vitesse_min']}"
                    + ("" if relance else " (pas de relance_vllm dans le profil)") + " — résultats non comparables")
        if relances:
            note += f", après {relances} relance(s) de vLLM"
        self.sonde = {"reglages": reg, "essais": essais, "relances": relances, "rapide": rapide}
        sauver("demarrage", self.cfg, {**(res or {}), "essais": essais, "relances": relances, "campagne": True})
        self.bilan.append({"phase": "S", "nom": "sonde", "etat": etat, "duree_s": round(time.time() - t0),
                           "note": note})

    def phase_1(self):
        if not (dossier_resultats() / "calibration.json").exists():
            print("Pas encore de calibration : on calibre d'abord.")
            self.bench("calibrer")
        return self.bench("capacite", *self.options_phase("capacite")), ""

    def phase_2(self):
        return self.bench("charge", *self.options_phase("charge")), ""

    def phase_3(self):
        commande = self.c.get("commande_rag")
        if commande:
            return self.lancer(commande, shell=True), ""
        return self.bench("rag", *self.options_phase("rag")), ""

    def phase_4(self):
        heures = self.args.endurance_heures
        if heures is None:
            heures = 0.1 if self.args.rapide else self.c.get("endurance_heures", 8)
        if not heures:
            return None, "endurance désactivée (0 h)"
        sondes, fichiers = [], []
        for noeud, hote in self.c.get("sondes", {}).items():
            f = dossier_resultats() / f"sonde-{noeud}-{time.strftime('%Y%m%d-%H%M%S')}.csv"
            sortie = open(f, "w")
            if hote:
                cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", hote, "python3", "-", "--periode", "10"]
                entree = open(DEPOT / "bench/sonde_noeud.py")
            else:
                cmd, entree = [sys.executable, str(DEPOT / "bench/sonde_noeud.py"), "--periode", "10"], subprocess.DEVNULL
            sondes.append((subprocess.Popen(cmd, stdin=entree, stdout=sortie, stderr=subprocess.DEVNULL), sortie))
            fichiers.append(f)
            print(f"  sonde {noeud} ({hote or 'locale'}) → {f}")
        try:
            args = ["--endurance", str(heures), "--creer-cles", *self.options_phase("endurance")]
            devs = 2 if self.args.rapide else self.c.get("endurance_devs")
            if devs:
                args += ["--devs", str(devs)]
            code = self.bench("charge", *args)
        finally:
            for proc, sortie in sondes:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                sortie.close()
        if fichiers:
            code_t = self.bench("thermique", *map(str, fichiers))
            code = code or code_t
        return code, f"{heures} h" + ("" if fichiers else ", sans sonde thermique")

    def phase_5(self):
        scenarios = self.cfg.get("pannes", [])
        if not self.args.pannes_manuelles:
            scenarios = [s for s in scenarios if s.get("commande")]
        if self.args.rapide and self.c.get("pannes_rapides"):
            scenarios = [s for s in scenarios if s["nom"] in self.c["pannes_rapides"]]
        if not scenarios:
            return None, "aucun scénario jouable sans surveillance (--pannes-manuelles pour les autres)"
        noms = ",".join(s["nom"] for s in scenarios)
        return self.bench("pannes", "--executer", "--scenarios", noms), noms

    def phase_6(self):
        return self.bench("limites", *self.options_phase("limites")), ""

    # ----

    def jouer(self, phases):
        debut_campagne = time.time()
        sonde = (self.proto.get("sonde_demarrage") or self.args.sonde_demarrage) and not self.args.rapide
        for n in phases:
            if n == 1 and sonde:
                try:
                    self.sonde_demarrage()
                except KeyboardInterrupt:
                    print("\nCampagne interrompue.")
                    break
            print(f"\n{'#' * 78}\n# Phase {n} — {NOMS[n]}   ({time.strftime('%H:%M:%S')})\n{'#' * 78}", flush=True)
            t0 = time.time()
            try:
                code, note = getattr(self, f"phase_{n}")()
            except KeyboardInterrupt:
                self.bilan.append({"phase": n, "nom": NOMS[n], "etat": "interrompue",
                                   "duree_s": round(time.time() - t0), "note": "Ctrl+C"})
                print("\nCampagne interrompue.")
                break
            etat = "sautée" if code is None else ("ok" if code == 0 else f"échec (code {code})")
            self.bilan.append({"phase": n, "nom": NOMS[n], "etat": etat, "duree_s": round(time.time() - t0),
                               "note": note})
            if code not in (None, 0) and self.args.arreter_sur_echec:
                print(f"\nArrêt : la phase {n} a échoué (--arreter-sur-echec).")
                break
        self.afficher(time.time() - debut_campagne)

    def afficher(self, duree):
        proto = f"protocole {self.args.protocole}, " if self.args.protocole else ""
        print(f"\n{'=' * 78}\nBilan de la campagne ({'rapide, ' if self.args.rapide else ''}{proto}profil {self.profil}, "
              f"{duree / 3600:.1f} h)\n{'=' * 78}")
        for b in self.bilan:
            symbole = {"ok": "✅", "sautée": "⏭", "lent": "⚠"}.get(b["etat"], "❌")
            print(f"  {symbole} phase {b['phase']} {b['nom']:<10} {b['etat']:<16} {b['duree_s'] / 60:6.1f} min  "
                  f"{b['note']}")
        f = dossier_resultats() / f"campagne-{time.strftime('%Y%m%d-%H%M%S')}.json"
        f.write_text(json.dumps({"profil": self.profil, "rapide": self.args.rapide, "protocole": self.args.protocole,
                                 "duree_s": round(duree), "sonde_demarrage": self.sonde, "phases": self.bilan},
                                indent=2, ensure_ascii=False))
        print(f"→ {f}\n")


def lancer(args):
    cfg = charger_config(args.profil)
    os.environ["BENCH_PROFIL"] = cfg["nom_profil"]
    c = Campagne(cfg, args)
    c.jouer(lire_phases(args.phases))
    print("Tableau go / no-go :", flush=True)
    c.bench("rapport")
    return 0 if all(b["etat"] in ("ok", "sautée", "lent") for b in c.bilan) else 1
