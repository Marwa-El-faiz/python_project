"""Choix du moteur CBIR actif (variable VISTORA_ENGINE) : le reste de l'application ne connaît que ce module.

  baseline      (défaut) moteur de référence classique, réel et mesurable : cbir/baseline_engine.py
  cbir_engine   le fichier cbir/cbir_engine.py : le BOUCHON aujourd'hui, le moteur de Meriem demain (même contrat)
  <module>      tout autre module importable respectant le contrat (ex. « cbir.mon_moteur »)

Le module est choisi à chaque appel : changer la variable (ou un test) change de moteur sans redémarrage.
"""
import importlib
import os

DEFAULT = "baseline"
ALIASES = {"baseline": "cbir.baseline_engine", "cbir_engine": "cbir.cbir_engine", "stub": "cbir.cbir_engine"}


def engine():
    name = os.environ.get("VISTORA_ENGINE", DEFAULT).strip() or DEFAULT
    return importlib.import_module(ALIASES.get(name, name))


def search_similar(image_path, top_k=10):
    return engine().search_similar(image_path, top_k=top_k)


def engine_label():
    mod = engine()
    return getattr(mod, "NAME", mod.__name__) + (" (bouchon)" if getattr(mod, "IS_STUB", False) else "")
