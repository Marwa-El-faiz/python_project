"""Filtrage des résultats CBIR par seuil de similarité (côté application web)."""


def filter_ranked(ranked, mode="absolute", min_score=0.50, ratio=0.80):
    """Garde les résultats assez proches. `ranked` : [(product_id, score), ...] trié du plus au moins similaire.

    - « absolute » : score >= min_score
    - « relative » : score >= ratio × meilleur score de CETTE recherche (s'adapte au moteur : utile quand les scores
      d'un modèle sont tous hauts ou tous bas)
    """
    if not ranked:
        return []
    if mode == "relative":
        limit = ratio * max(s for _, s in ranked)
    else:
        limit = min_score
    return [(pid, s) for pid, s in ranked if s >= limit]
