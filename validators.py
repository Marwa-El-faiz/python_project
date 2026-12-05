"""Validation des images téléversées (côté serveur)."""
import io

from PIL import Image, UnidentifiedImageError

from config import ALLOWED_EXT, ALLOWED_FORMATS, MAX_MB, MAX_PIXELS

Image.MAX_IMAGE_PIXELS = 40_000_000   # filet de sécurité de Pillow ; la vraie limite est MAX_PIXELS (validate_image)


def validate_image(file):
    """Contrôles SERVEUR : extension, taille, contenu réellement image. Retourne (image PIL, erreur)."""
    name = file.filename or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        return None, "Format non pris en charge. Utilisez une image JPG, PNG ou WEBP."
    data = file.read(MAX_MB * 1024 * 1024 + 1)
    if not data:
        return None, "Le fichier est vide."
    if len(data) > MAX_MB * 1024 * 1024:
        return None, "Image trop lourde : %d Mo maximum." % MAX_MB
    too_big = "Image trop grande : %d mégapixels maximum." % (MAX_PIXELS // 1_000_000)
    try:
        img = Image.open(io.BytesIO(data))             # lecture de l'en-tête seulement, rien n'est décodé
        if img.format not in ALLOWED_FORMATS:
            return None, "Format non pris en charge. Utilisez une image JPG, PNG ou WEBP."
        if img.width * img.height > MAX_PIXELS:        # AVANT verify() et load() : protège la mémoire
            return None, too_big
        img.verify()                                   # vérifie l'intégrité
        img = Image.open(io.BytesIO(data))             # ré-ouvrir après verify()
        img.load()
    except Image.DecompressionBombError:
        return None, too_big
    except (UnidentifiedImageError, OSError, ValueError):
        return None, "Ce fichier n'est pas une image lisible."
    return img, None

