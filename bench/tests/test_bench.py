"""Tests de la suite elle-même, contre le faux serveur (aucun GPU ni service requis).

  python3 -m unittest bench.tests.test_bench -v      (depuis la racine du dépôt, ~1 min)
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from bench import commun
from bench.tests import faux_serveur

DEPOT = Path(__file__).resolve().parents[2]


class TestUnitaires(unittest.TestCase):
    def test_centile(self):
        self.assertEqual(commun.centile([1, 2, 3, 4, 5], 50), 3)
        self.assertAlmostEqual(commun.centile([0, 10], 95), 9.5)
        self.assertIsNone(commun.centile([None], 95))

    def test_tpot_et_resume(self):
        m = commun.Mesure("x", 0, statut=200, ttft=1.0, duree=3.0, tokens_sortie=21)
        self.assertAlmostEqual(m.tpot, 0.1)
        r = commun.resumer([m, commun.Mesure("x", 0, statut=429, erreur="trop")], 10)
        self.assertEqual(r["taux_erreur"], 0.5)
        self.assertEqual(r["erreurs"], {"429": 1})
        self.assertAlmostEqual(r["vitesse_p95"], 10.0)

    def test_cle_directe(self):
        self.assertEqual(commun.cle_directe({}, "maitre"), "maitre")
        os.environ["BENCH_TEST_CLE_VLLM"] = "sk-vllm"
        try:
            self.assertEqual(commun.cle_directe({"cle_env": "BENCH_TEST_CLE_VLLM"}, "maitre"), "sk-vllm")
            self.assertEqual(commun.cle_metriques({"metriques_cle_env": "BENCH_TEST_CLE_VLLM"}), "sk-vllm")
            self.assertEqual(commun.cle_metriques({}), "")
        finally:
            del os.environ["BENCH_TEST_CLE_VLLM"]
        with self.assertRaises(SystemExit):
            commun.cle_directe({"cle_env": "BENCH_TEST_CLE_ABSENTE"}, "maitre")

    def test_profil_par_hote_et_dernier_par_profil(self):
        import socket
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d) / "config.toml"
            conf.write_text(f'profil_defaut = "a"\n[profils_par_hote]\n"{socket.gethostname()}" = "b"\n'
                            '[profils.a]\n[profils.b]\n')
            ancien = {k: os.environ.pop(k, None) for k in ("BENCH_CONFIG", "BENCH_PROFIL", "BENCH_RESULTATS")}
            os.environ["BENCH_CONFIG"], os.environ["BENCH_RESULTATS"] = str(conf), d
            try:
                self.assertEqual(commun.charger_config()["nom_profil"], "b")          # machine connue
                self.assertEqual(commun.charger_config("a")["nom_profil"], "a")       # --profil gagne
                for i, (profil, val) in enumerate((("b", 1), ("a", 2))):
                    f = Path(d) / f"pannes-2026120{i}.json"
                    f.write_text(json.dumps({"profil": profil, "v": val}))
                    os.utime(f, (time.time() + i, time.time() + i))
                self.assertEqual(commun.dernier("pannes")["v"], 2)
                self.assertEqual(commun.dernier("pannes", "b")["v"], 1)              # pas celui de l'autre profil
                (Path(d) / "reseau-x.json").write_text(json.dumps({"v": 3}))         # sans profil : vaut pour tous
                self.assertEqual(commun.dernier("reseau", "b")["v"], 3)
            finally:
                for k, v in ancien.items():
                    os.environ.pop(k, None)
                    if v is not None:
                        os.environ[k] = v

    def test_fenetre_endurance_par_heure_de_fin(self):
        from bench.charge import finies_dans
        courte = commun.Mesure(modele="m", debut=100.0, duree=5.0)
        longue = commun.Mesure(modele="m", debut=100.0, duree=900.0)   # commence en fenêtre 1, finit en 2
        self.assertEqual(finies_dans([courte, longue], 100, 700), [courte])
        self.assertEqual(finies_dans([courte, longue], 700, 1300), [longue])

    def test_generateur_longueur(self):
        g = commun.Generateur(graine=1, tokens_par_mot=2.0)
        self.assertEqual(len(g.texte(1000).split()), 500)


class TestBoutEnBout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = faux_serveur.demarrer(0)
        url = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.tmp = Path(tempfile.mkdtemp(prefix="bench-test-"))
        agent = DEPOT / "bench/tests/faux_agent.sh"
        panne = f"{sys.executable} -c \"import urllib.request; urllib.request.urlopen('{url}/__panne?duree=3')\""
        profil = f"""
[profils.test]
passerelle = "{url}"
metriques = ["{url}/metrics"]
[profils.test.roles.code-agent]
modele = "faux"
direct = "{url}"
[profils.test.roles.fast]
modele = "faux-fast"
direct = "{url}"
[profils.test.slo]
genou_code_agent = 2
genou_fast = 2
[profils.test.slo.vitesse_min]
code-agent = 50.0
fast = 50.0
[profils.test.capacite]
niveaux = [1, 2]
longueurs = [500, 60000]
duree_palier_s = 2
max_tokens = 20
[profils.test.charge]
paliers = [2, 3]
palier_cible = 3
duree_palier_s = 4
etapes = [2, 3]
contexte_debut = 200
contexte_fin = 1000
systeme_tokens = 100
reflexion_s = [0.1, 0.3]
max_tokens = 20
prob_rag = 0.5
modele_embeddings = "emb"
max_parallel_par_cle = 2
[profils.test.charge.melange]
code-agent = 0.7
fast = 0.3
[profils.test.rag]
backend = "tei"
embed = "{url}"
rerank = "{url}"
qdrant = "{url}"
collection = "docs_internes"
questions = "bench/donnees/questions_rag_exemple.jsonl"
concurrences = [1, 2]
requetes_par_niveau = 10
candidats_rerank = 50
[profils.test.limites]
role = "code-agent"
requetes_gourmandes = 6
plafond_sans_max_tokens = 8192
concurrence_outils = 4
essais_outils = 8
[[profils.test.pannes]]
nom = "panne-simulee"
role = "code-agent"
consigne = "panne de 3 s"
commande = '''{panne}'''
[profils.test.journaux.commandes]
debut = "echo debut={{debut}}"
echec = "echo raté >&2; exit 3"
[profils.test.campagne]
endurance_heures = 0.003
[profils.test.campagne.args]
endurance = ["--fenetre", "3"]
limites = ["--tests", "trop-long,sans-max"]
[profils.test.campagne.sondes]
local = ""
[profils.test.qualite]
taches = "bench/donnees/taches"
commande_agent = ["sh", "{agent}"]
"""
        cfg = cls.tmp / "config.toml"
        cfg.write_text((DEPOT / "bench/config.toml").read_text() + profil)
        cls.env = {**os.environ, "BENCH_CONFIG": str(cfg), "BENCH_RESULTATS": str(cls.tmp / "resultats"),
                   "BENCH_PROFIL": "test", "BENCH_CLE": "sk-maitre-test"}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def bench(self, *args, timeout=180):
        p = subprocess.run([sys.executable, "-m", "bench", *args], cwd=DEPOT, env=self.env,
                           capture_output=True, text=True, timeout=timeout)
        self.assertEqual(p.returncode, 0, msg=f"bench {' '.join(args)}\n{p.stdout[-3000:]}\n{p.stderr[-3000:]}")
        return p.stdout

    def resultat(self, phase):
        f = sorted((self.tmp / "resultats").glob(f"{phase}-*.json"))
        self.assertTrue(f, f"aucun résultat {phase}")
        return json.loads(f[-1].read_text())

    def test_1_calibrer_et_capacite(self):
        self.bench("calibrer")
        ratio = json.loads((self.tmp / "resultats/calibration.json").read_text())["tokens_par_mot"]
        self.assertTrue(1.0 < ratio < 2.0, ratio)
        sortie = self.bench("capacite", "--mode", "les-deux")
        self.assertIn("ignoré (dépasse le contexte", sortie)
        r = self.resultat("capacite")
        essai = r["roles"]["code-agent"]["essais"][0]
        self.assertEqual(essai["genou"], 2)
        p = essai["paliers"][0]
        self.assertGreater(p["requetes"], 0)
        self.assertEqual(p["taux_erreur"], 0)
        self.assertIsNotNone(p["metriques"]["kv_max"])
        self.assertEqual({e["mode"] for e in r["roles"]["fast"]["essais"]}, {"froid", "prefixe"})
        # Journaux collectés en fin de phase, une commande en échec ne bloque rien
        d = sorted((self.tmp / "resultats/journaux").glob("capacite-*"))[-1]
        bilan = json.loads((d / "bilan.json").read_text())
        self.assertEqual(bilan["code_retour_phase"], 0)
        self.assertEqual(bilan["commandes"]["echec"]["code"], 3)
        self.assertRegex((d / "debut.txt").read_text(), r"debut=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
        self.assertIn("raté", (d / "echec.txt").read_text())
        self.bench("journaux", "--minutes", "5")
        self.assertTrue(list((self.tmp / "resultats/journaux").glob("manuel-*/debut.txt")))

    def test_1b_capacite_arret_si_injoignable(self):
        cfg = self.tmp / "config-mort.toml"
        cfg.write_text(Path(self.env["BENCH_CONFIG"]).read_text().replace(
            '[profils.test.roles.code-agent]\nmodele = "faux"\ndirect = "http://127.0.0.1:',
            '[profils.test.roles.code-agent]\nmodele = "faux"\ndirect = "http://127.0.0.1:1#'))
        debut = time.monotonic()
        p = subprocess.run([sys.executable, "-m", "bench", "capacite", "--roles", "code-agent", "--duree", "30",
                            "--longueurs", "500", "--niveaux", "1"], cwd=DEPOT,
                           env={**self.env, "BENCH_CONFIG": str(cfg)}, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("Arrêt : aucune requête n'aboutit (statut 0", p.stdout)
        self.assertLess(time.monotonic() - debut, 20)

    def test_2_charge(self):
        self.bench("charge", "--creer-cles")
        r = self.resultat("charge")
        self.assertEqual([p["devs"] for p in r["paliers"]], [2, 3])
        p = r["paliers"][-1]
        self.assertEqual(p["taux_erreur"], 0, p)
        self.assertEqual(p["surcout_p95_ms"], 4.2)
        self.assertGreater(p["rag"]["appels"], 0)
        self.assertEqual(r["cles_distinctes"], 3)
        self.assertTrue(all("en_cours_fin" in x for x in r["paliers"]))

    def test_3_endurance(self):
        self.bench("charge", "--endurance", "0.003", "--devs", "2", "--fenetre", "3")
        r = self.resultat("endurance")
        self.assertGreaterEqual(len(r["endurance"]["fenetres"]), 3)
        self.assertIn("en_cours_fin", r["endurance"]["fenetres"][0])

    def test_4_rag(self):
        self.bench("rag")
        r = self.resultat("rag")
        self.assertEqual(r["rappel"]["rappel5_avec_reranker"], 1.0)
        self.assertEqual(r["latences"]["rerank"][0]["erreurs"], 0)
        self.assertIsNotNone(r["latences"]["recherche"][0]["p95_ms"])

    def test_5_pannes(self):
        self.bench("pannes", "--executer", "--delai-max", "60", timeout=120)
        s = self.resultat("pannes")["scenarios"][0]
        self.assertGreater(s["echecs"], 0)
        self.assertEqual(set(s["erreurs"]), {"503"})
        self.assertTrue(s["reussi"])
        self.assertLess(s["impact_s"], 10)

    def test_6_limites(self):
        self.bench("calibrer")
        self.bench("limites")
        r = self.resultat("limites")
        self.assertEqual(r["trop_long"]["statut"], 400, r["trop_long"])
        self.assertTrue(r["gourmand"]["reussi"], r["gourmand"])
        self.assertTrue(r["sans_max"]["reussi"])
        self.assertEqual(r["outils"]["mal_formes"], 0)
        self.assertTrue(r["outils"]["reussi"])

    def test_7_qualite(self):
        self.bench("qualite")
        t = self.resultat("qualite")["tickets"][0]
        self.assertTrue(t["reussi"], t)
        self.assertEqual(t["fichiers_proteges_modifies"], ["tests/test_tampon.c"])

    def test_8_thermique_et_rapport(self):
        f = self.tmp / "sonde-spark1.csv"
        with open(f, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["horodatage", "hote", "freq_sm_mhz", "puissance_w", "temp_gpu_c", "acpi_max_c",
                        "mem_dispo_go", "swap_utilise_go", "charge1"])
            t0 = time.time()
            for i in range(30):
                w.writerow([t0 + 10 * i + (200 if i > 20 else 0), "spark1", 1800 - i, 150, 60, 70 + i % 3, 40, 0, 4])
        self.bench("thermique", str(f))
        th = self.resultat("thermique")
        self.assertFalse(th["reussi"])                 # trou de 200 s dans le journal
        self.assertTrue(th["noeuds"][0]["trous_s"])
        sortie = self.bench("rapport")
        self.assertIn("Go / no-go", sortie)
        self.assertIn("Genou de code-agent", sortie)

    def test_9_campagne(self):
        sortie = self.bench("campagne", "--phases", "0,1,4-6", timeout=300)
        self.assertIn("Bilan de la campagne", sortie)
        self.assertIn("Go / no-go", sortie)
        c = self.resultat("campagne")
        etats = {b["phase"]: b["etat"] for b in c["phases"]}
        self.assertEqual(etats, {0: "sautée", 1: "ok", 4: "ok", 5: "ok", 6: "ok"}, c)
        self.assertIn("panne-simulee", next(b["note"] for b in c["phases"] if b["phase"] == 5))
        self.assertTrue(list(self.tmp.glob("resultats/sonde-local-*.csv")))

    def test_10_campagne_reseau_arret_relance(self):
        trace = self.tmp / "pile.txt"
        cfg = self.tmp / "config-reseau.toml"
        cfg.write_text(Path(self.env["BENCH_CONFIG"]).read_text().replace("[profils.test.campagne]\n", f"""[profils.test.campagne]
arret_avant_reseau = ["echo arret >> {trace}"]
relance_apres_reseau = ["echo relance >> {trace}"]
attente_vllm_s = 30
[profils.test.campagne.reseau]
NOEUDS = "personne@127.0.0.1"
IB_DEV = "x"
IFACE = "y"
"""))
        p = subprocess.run([sys.executable, "-m", "bench", "campagne", "--phases", "0"], cwd=DEPOT, stdin=subprocess.DEVNULL,
                           env={**self.env, "BENCH_CONFIG": str(cfg)}, capture_output=True, text=True, timeout=120)
        # Pas d'accès ssh par clé : la vérification échoue sans demander de mot de passe, et la pile n'est pas touchée
        self.assertIn("ssh-copy-id personne@127.0.0.1", p.stdout)
        self.assertFalse(trace.exists(), "la pile ne doit pas être arrêtée si la vérification échoue")
        phase = self.resultat("campagne")["phases"][0]
        self.assertEqual(phase["etat"], "échec (code 2)")
        self.assertIn("pile laissée allumée", phase["note"])

    def test_11_campagne_reseau_relance_apres_echec(self):
        # Vérification réussie (faux reseau.sh), mesure en échec : la pile est arrêtée puis relancée et attendue
        trace = self.tmp / "pile2.txt"
        faux = self.tmp / "faux-reseau.sh"
        faux.write_text('#!/usr/bin/env bash\n[[ ${1:-} == --verifier ]] && exit 0\nexit 127\n')
        cfg = self.tmp / "config-reseau2.toml"
        cfg.write_text(Path(self.env["BENCH_CONFIG"]).read_text().replace("[profils.test.campagne]\n", f"""[profils.test.campagne]
arret_avant_reseau = ["echo arret >> {trace}"]
relance_apres_reseau = ["echo relance >> {trace}"]
attente_vllm_s = 30
script_reseau = "{faux}"
[profils.test.campagne.reseau]
FAUX_RESEAU = "1"
"""))
        p = subprocess.run([sys.executable, "-m", "bench", "campagne", "--phases", "0"], cwd=DEPOT,
                           stdin=subprocess.DEVNULL, env={**self.env, "BENCH_CONFIG": str(cfg)},
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(trace.read_text().split(), ["arret", "relance"], p.stdout)
        self.assertIn("vLLM prêt", p.stdout)
        self.assertEqual(self.resultat("campagne")["phases"][0]["etat"], "échec (code 127)")

    def test_12_sonde_demarrage(self):
        self.bench("demarrage", "--duree", "3", "--longueur", "500")
        d = self.resultat("demarrage")
        self.assertTrue(d["rapide"], d)
        self.assertGreater(d["requetes_chaudes"], 0)
        p = subprocess.run([sys.executable, "-m", "bench", "demarrage", "--duree", "2", "--longueur", "500",
                            "--seuil", "1000000"], cwd=DEPOT, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("lent", p.stdout)

    def test_13_campagne_protocole_reference(self):
        # Sonde toujours « lente » (seuil inatteignable) : 2 relances de vLLM, puis la campagne continue et le signale
        trace = self.tmp / "relances.txt"
        cfg = self.tmp / "config-protocole.toml"
        cfg.write_text(Path(self.env["BENCH_CONFIG"]).read_text().replace("[profils.test.campagne]\n", f"""[profils.test.campagne]
relance_vllm = ["echo relance >> {trace}"]
attente_vllm_s = 30
[profils.test.campagne.protocoles.ref]
sonde_demarrage = true
relances_max = 2
[profils.test.campagne.protocoles.ref.args]
capacite = ["--longueurs", "500", "--niveaux", "1,2", "--niveaux-froid", "1", "--duree", "1"]
[profils.test.demarrage]
longueur = 500
duree_s = 2
vitesse_min = 1000000.0
"""))
        p = subprocess.run([sys.executable, "-m", "bench", "campagne", "--protocole", "ref", "--phases", "1"],
                           cwd=DEPOT, stdin=subprocess.DEVNULL, env={**self.env, "BENCH_CONFIG": str(cfg)},
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(p.returncode, 0, p.stdout[-3000:] + p.stderr[-3000:])
        self.assertEqual(trace.read_text().split(), ["relance", "relance"], p.stdout)
        c = self.resultat("campagne")
        self.assertEqual(c["protocole"], "ref")
        etats = {b["phase"]: b["etat"] for b in c["phases"]}
        self.assertEqual(etats, {"S": "lent", 1: "ok"}, c)
        self.assertEqual(c["sonde_demarrage"]["relances"], 2)
        self.assertEqual(len(c["sonde_demarrage"]["essais"]), 3)
        cap = self.resultat("capacite")
        self.assertEqual(cap["niveaux_froid"], [1])
        modes = {(e["mode"], len(e["paliers"])) for e in cap["roles"]["code-agent"]["essais"]}
        self.assertEqual(modes, {("froid", 1), ("prefixe", 2)})
        p = subprocess.run([sys.executable, "-m", "bench", "campagne", "--protocole", "inconnu", "--phases", "1"],
                           cwd=DEPOT, env={**self.env, "BENCH_CONFIG": str(cfg)}, capture_output=True, text=True)
        self.assertIn("Protocole inconnu", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
