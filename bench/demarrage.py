"""Sonde de démarrage : vLLM est-il parti en mode « rapide » ou « lent » ?

  python3 -m bench demarrage                 1 client, prompt de 32K en mode prefixe, 3 min, en direct sur vLLM
  python3 -m bench demarrage --seuil 28      vitesse p95 minimale attendue (tok/s, requête la plus lente)

Pourquoi : sur le duo, la vitesse d'un client seul dépend du démarrage de vLLM (constaté le 10/12/2026 :
~24 tok/s ou ~30 tok/s avec exactement la même config, sans cause trouvée : ni la mémoire, ni les fréquences
GPU, ni NCCL, ni les cœurs CPU). Une campagne lancée sur un démarrage « lent » n'est pas comparable à une
campagne lancée sur un démarrage « rapide ». La sonde mesure ce mode avant de commencer.

La mesure : 1 client en boucle, mode prefixe (comme la phase 1), la 1re requête (préfixe froid) est écartée ;
la vitesse retenue est le p95 des vitesses de génération par requête (tok/s), c'est-à-dire la plus lente.
En mode rapide, toutes les requêtes tournent à ~30 tok/s (p95 ≈ médiane) ; en mode lent, une partie seulement
ralentit : la médiane peut rester à 27-30 tok/s, mais le p95 tombe à 22-26 (7 runs du 9 et 10/12/2026).
Le prompt de 32K sépare mieux les deux modes que 4K.

Code de sortie : 0 si la vitesse atteint le seuil, 1 sinon. Réglages dans [profils.<nom>.demarrage] :
longueur, duree_s, max_tokens, vitesse_min, role. La campagne s'en sert avec --protocole reference
(ou --sonde-demarrage) : si la sonde est sous le seuil, vLLM est relancé (`relance_vllm`) et la sonde refaite.
"""
from bench.capacite import CONSIGNE, SUFFIXE, palier
from bench.commun import (Generateur, charger_config, cle_directe, cle_maitre, cle_metriques, resumer, role,
                          sauver)

DEFAUTS = {"longueur": 32000, "duree_s": 180, "max_tokens": 512, "vitesse_min": 28.0}


def options(p):
    p.add_argument("--role", help="rôle mesuré (défaut : demarrage.role, sinon le premier rôle du profil)")
    p.add_argument("--longueur", type=int, help="longueur du prompt en tokens (défaut 32000)")
    p.add_argument("--duree", type=float, help="durée de la mesure en secondes (défaut 180)")
    p.add_argument("--seuil", type=float, help="vitesse p95 minimale en tok/s (défaut 28)")


def reglages(cfg, args=None) -> dict:
    r = {**DEFAUTS, **cfg.get("demarrage", {})}
    if args is not None:
        for cle, valeur in (("role", args.role), ("longueur", args.longueur), ("duree_s", args.duree),
                            ("vitesse_min", args.seuil)):
            if valeur:
                r[cle] = valeur
    r.setdefault("role", next(iter(cfg["roles"])))
    return r


def mesurer(cfg, reg: dict) -> dict:
    """Mesure la vitesse d'un client seul. Renvoie le résumé, avec `rapide` (True / False)."""
    r = role(cfg, reg["role"])
    cle_d = cle_directe(r, cle_maitre())
    lng = int(reg["longueur"])
    g = Generateur(graine=f"demarrage-{lng}")
    prefixe = g.unique() + "\n" + g.texte(max(lng - SUFFIXE, 0))

    def fabrique(i, k):
        return [{"role": "user", "content": prefixe + "\n" + Generateur().texte(min(SUFFIXE, lng)) + CONSIGNE}]

    print(f"Sonde de démarrage : 1 client, {lng} tokens, {reg['duree_s']:.0f} s, sur {r['direct']} "
          f"(seuil {reg['vitesse_min']} tok/s)…", flush=True)
    mesures, ecoule, _ = palier(r["direct"], cle_d, r["modele"], 1, reg["duree_s"], fabrique,
                                int(reg["max_tokens"]), cfg.get("metriques", []), cle_metriques(cfg))
    chaudes = [m for m in mesures if m.info["rang"] > 0]
    res = resumer(chaudes or mesures, ecoule)
    vitesse = res["vitesse_p95"]
    res.update({"role": reg["role"], "longueur": lng, "seuil": reg["vitesse_min"],
                "requetes_chaudes": len(chaudes), "vitesse": vitesse,
                "rapide": vitesse is not None and vitesse >= reg["vitesse_min"]})
    etat = "✅ rapide" if res["rapide"] else "⚠ lent"
    print(f"  {etat} : {vitesse} tok/s au p95, médiane {res['vitesse_p50']} ({len(chaudes)} requêtes chaudes), "
          f"TTFT p50 {res['ttft_p50_s']} s, "
          f"ITL p99 {res['itl_p99_ms']} ms", flush=True)
    return res


def lancer(args):
    cfg = charger_config(args.profil)
    res = mesurer(cfg, reglages(cfg, args))
    sauver("demarrage", cfg, res)
    return 0 if res["rapide"] else 1
