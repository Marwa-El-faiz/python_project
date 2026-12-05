"""Phase 6 : outil d'évaluation du moteur CBIR (Precision@K, MRR, seuil proposé) — fonctions pures et lancement complet."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import evaluate_cbir as ev  # noqa: E402

CATS = {1: "Maison", 2: "Maison", 3: "Mode", 4: "Mode", 5: "Beauté"}


def test_precision_at_k():
    flags = [True, False, True, False]
    assert ev.precision_at_k(flags, 1) == 1 and ev.precision_at_k(flags, 2) == .5 and ev.precision_at_k(flags, 4) == .5


def test_precision_divise_par_k_meme_si_moins_de_resultats():
    assert ev.precision_at_k([True], 5) == .2                    # 1 bon sur 5 attendus, pas 1 sur 1


def test_rang_inverse():
    assert ev.reciprocal_rank([False, False, True]) == pytest.approx(1 / 3)
    assert ev.reciprocal_rank([False, False]) == 0 and ev.reciprocal_rank([]) == 0


def test_seuil_separe_bons_et_mauvais():
    samples = [(.9, True), (.85, True), (.8, True), (.5, False), (.45, False), (.4, False)]
    best = ev.suggest_threshold(samples)
    assert best["threshold"] == .8 and best["precision"] == 1 and best["recall"] == 1
    assert best["separation"] > .3


def test_seuil_impossible_sans_les_deux_groupes():
    assert ev.suggest_threshold([(.9, True), (.8, True)]) is None
    assert ev.suggest_threshold([(.4, False)]) is None
    assert ev.suggest_threshold([]) is None


def test_seuil_prefere_la_precision():
    # un mauvais résultat très bien noté : garder tous les bons coûterait un mauvais -> F0,5 monte le seuil
    samples = [(.95, True), (.9, True), (.7, False), (.65, True)]
    assert ev.suggest_threshold(samples)["threshold"] == .9


def parfait(path, top_k=10):
    return [(1, .9), (2, .8), (3, .4), (4, .3), (5, .2)][:top_k]


def test_evaluate_moteur_parfait_pour_maison():
    r = ev.evaluate(parfait, [("a.jpg", "Maison", None)], CATS, top_k=5)
    s = r["summary"]
    assert s["top1"] == 1 and s["mrr"] == 1 and s["p"][1] == 1 and s["p"][3] == pytest.approx(2 / 3)
    assert s["by_category"]["Maison"]["p1"] == 1


def test_evaluate_exclut_la_requete_elle_meme():
    r = ev.evaluate(parfait, [("a.jpg", "Maison", 1)], CATS, top_k=2)          # le produit 1 est la photo requête
    assert [round(s, 1) for s in r["queries"][0]["scores"]] == [.8, .4]
    assert r["queries"][0]["flags"] == [True, False]


def test_evaluate_moteur_qui_ne_renvoie_rien():
    r = ev.evaluate(lambda p, top_k=10: [], [("a.jpg", "Maison", None)], CATS)
    assert r["summary"]["top1"] == 0 and r["summary"]["mrr"] == 0 and r["queries"][0]["top1_category"] is None


def test_dossier_de_requetes(tmp_path):
    (tmp_path / "maison").mkdir()
    (tmp_path / "maison" / "a.jpg").write_bytes(b"x")
    (tmp_path / "maison" / "note.txt").write_text("ignoré")
    (tmp_path / "electronique").mkdir()
    (tmp_path / "electronique" / "b.png").write_bytes(b"x")
    q = ev.queries_from_folder(str(tmp_path))
    assert sorted((os.path.basename(p), c) for p, c, _ in q) == [("a.jpg", "Maison"), ("b.png", "Électronique")]


def test_dossier_de_requetes_inconnu_refuse(tmp_path):
    (tmp_path / "voitures").mkdir()
    with pytest.raises(SystemExit):
        ev.queries_from_folder(str(tmp_path))


def test_rapport_signale_le_bouchon():
    r = ev.evaluate(parfait, [("a.jpg", "Maison", None)], CATS, top_k=5)
    assert "BOUCHON" in ev.render_report(r, "cbir.cbir_engine", True, "catalogue (leave-one-out)", 5)
    assert "BOUCHON" not in ev.render_report(r, "moteur", False, "photos de requête", 5)


def test_lancement_complet_sur_la_base_du_projet(tmp_path, capsys):
    out = tmp_path / "rapport.md"
    ev.main(["--self", "--out", str(out), "--json", str(tmp_path / "r.json")])
    text = out.read_text(encoding="utf-8")
    assert "Precision@1" in text and "Seuil d'affichage proposé" in text and (tmp_path / "r.json").exists()
    assert "Precision@1" in capsys.readouterr().out
