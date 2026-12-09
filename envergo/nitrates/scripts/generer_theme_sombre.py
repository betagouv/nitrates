"""Genere la feuille du dark mode de l'admin nitrates (#720).

Les feuilles de l'admin (editeur d'arbre surtout : ~250 couleurs en dur) sont
ecrites pour un fond clair. Plutot que de maintenir a la main un double de
chaque regle, ce script relit les CSS sources et ecrit, pour chaque regle
qui porte une couleur, la meme regle prefixee de `.theme-sombre` avec des
couleurs converties :

- fonds clairs (blanc, pastels)  -> fonds sombres de la meme teinte ;
- textes sombres                 -> textes clairs de la meme teinte ;
- couleurs vives (boutons, tags) -> gardees, eclaircies si c'est du texte ;
- bordures claires               -> bordures sombres discretes.

Les blocs `@media (prefers-color-scheme: dark)` deja ecrits a la main dans les
sources sont repris tels quels (prefixes), apres les regles generees : ils
gagnent.

Les regles deja prefixees `.theme-sombre` dans les sources (ecrites a la
main) ne sont pas reconverties.

La classe `theme-sombre` est posee sur <html> par static/nitrates_admin/theme.js
(choix du bouton clair / sombre / auto, partage avec l'admin Django).

Relancer apres toute modification des CSS sources :
    python envergo/nitrates/scripts/generer_theme_sombre.py
(le test test_theme_sombre_a_jour echoue tant que ce n'est pas fait).
"""

import colorsys
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]  # envergo/
SORTIE = RACINE / "static" / "nitrates_admin" / "theme_sombre.css"

SOURCES_CSS = [
    "static/nitrates_admin/yaml_tree.css",
    "static/nitrates_admin/contenu_rich_editor.css",
    "static/nitrates_admin/referentiels_list.css",
]
# Gabarits dont les blocs <style> sont repris (pages de l'admin nitrates).
GABARITS = [
    "templates/nitrates_admin",
    "templates/admin/nitrates",
    "templates/nitrates/admin",
]
# Pages qui ont deja leur propre theme sombre complet, ou hors admin.
EXCLUS = {
    "templates/nitrates_admin/base.html",
}

PROPRIETES_TEXTE = {"color", "caret-color", "text-decoration-color", "fill", "stroke"}
PROPRIETES_FOND = {"background", "background-color"}
PROPRIETES_BORDURE_PREFIXES = ("border", "outline")

COULEURS_NOMMEES = {
    "white": "#ffffff",
    "black": "#000000",
    "whitesmoke": "#f5f5f5",
    "gainsboro": "#dcdcdc",
    "lightgray": "#d3d3d3",
    "lightgrey": "#d3d3d3",
    "silver": "#c0c0c0",
    "gray": "#808080",
    "grey": "#808080",
}

MOTIF_COULEUR = re.compile(
    r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3,4}\b"
    r"|rgba?\([^)]*\)"
    r"|\b(?:" + "|".join(COULEURS_NOMMEES) + r")\b"
)


# ─── Couleurs ──────────────────────────────────────────────────────────────


def _lire(c):
    """-> (r, g, b, a) en 0..1, ou None."""
    c = COULEURS_NOMMEES.get(c.lower(), c)
    if c.startswith("#"):
        h = c[1:]
        if len(h) in (3, 4):
            h = "".join(x * 2 for x in h)
        r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))  # noqa: E203
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    m = re.match(r"rgba?\(([^)]*)\)", c)
    if not m:
        return None
    morceaux = [p for p in re.split(r"[\s,/]+", m.group(1).strip()) if p]
    if len(morceaux) < 3:
        return None

    def canal(v):
        return float(v[:-1]) / 100 if v.endswith("%") else float(v) / 255

    try:
        r, g, b = (canal(v) for v in morceaux[:3])
        a = 1.0
        if len(morceaux) > 3:
            v = morceaux[3]
            a = float(v[:-1]) / 100 if v.endswith("%") else float(v)
    except ValueError:
        return None
    return r, g, b, a


def _ecrire(r, g, b, a):
    rgb = "#" + "".join(f"{round(max(0, min(1, v)) * 255):02x}" for v in (r, g, b))
    if a >= 0.999:
        return rgb
    return f"rgb({round(r * 255)} {round(g * 255)} {round(b * 255)} / {round(a, 3)})"


def _convertir(couleur, role):
    lu = _lire(couleur)
    if lu is None:
        return couleur
    r, g, b, a = lu
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    vive = s > 0.45 and 0.18 < light < 0.66
    if role == "texte":
        if light > 0.85:
            return couleur  # texte blanc : il est sur un fond vif, on le garde
        if vive or light >= 0.5:
            # Deja clair, ou couleur vive : meme teinte, assez claire.
            light = max(light, 0.72)
        else:
            light = max(1 - light, 0.62)
        s = min(s, 0.85)
    elif role == "fond":
        if a < 0.999 and light < 0.2:
            return couleur  # ombre / voile noir
        if light < 0.2:
            return couleur  # deja sombre (zones de code)
        if vive:
            light = min(light, 0.42)
        elif light > 0.75:
            light = 0.11 + (1 - light) * 0.75
            s = min(s, 0.4)
        else:
            light = max(0.14, min(0.45, 1 - light))
    else:  # bordure
        if vive:
            light = max(light, 0.5)
        elif light > 0.6:
            light = 0.24 + (1 - light) * 0.4
            s = min(s, 0.35)
        else:
            light = max(1 - light, 0.45)
    r, g, b = colorsys.hls_to_rgb(h, light, s)
    return _ecrire(r, g, b, a)


def _role(propriete):
    if propriete.startswith("--"):
        # Variables CSS : le role se lit dans le nom (--tag-bg-x, --tag-fg-x).
        if re.search(r"-(bg|fond|background)\b", propriete):
            return "fond"
        if re.search(r"-(fg|color|texte|text)\b", propriete):
            return "texte"
        if "border" in propriete:
            return "bordure"
        return None
    if propriete in PROPRIETES_TEXTE:
        return "texte"
    if propriete in PROPRIETES_FOND or propriete.startswith("background"):
        return "fond"
    if propriete.startswith(PROPRIETES_BORDURE_PREFIXES) or propriete in (
        "box-shadow",
        "text-shadow",
        "column-rule",
    ):
        return "bordure"
    return None


def convertir_declaration(propriete, valeur):
    """Declaration convertie, ou None si elle ne porte pas de couleur."""
    role = _role(propriete)
    if role is None or not MOTIF_COULEUR.search(valeur):
        return None
    if propriete in ("box-shadow", "text-shadow"):
        # Les ombres restent sombres : on ne les touche pas.
        return None
    if "gradient" in valeur:
        role = "fond"
    return MOTIF_COULEUR.sub(lambda m: _convertir(m.group(0), role), valeur)


# ─── CSS ───────────────────────────────────────────────────────────────────


def _sans_commentaires(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # Instructions sans bloc (@charset, @import) : elles colleraient a la
    # regle suivante.
    return re.sub(r"@(charset|import)[^;{]*;", "", css)


def _blocs(css):
    """Decoupe en [(prelude, corps)] au premier niveau d'accolades."""
    blocs, i, n = [], 0, len(css)
    while i < n:
        ouverture = css.find("{", i)
        if ouverture == -1:
            break
        prelude = css[i:ouverture].strip()
        profondeur, j = 1, ouverture + 1
        while j < n and profondeur:
            if css[j] == "{":
                profondeur += 1
            elif css[j] == "}":
                profondeur -= 1
            j += 1
        blocs.append((prelude, css[ouverture + 1 : j - 1]))  # noqa: E203
        i = j
    return blocs


def _declarations(corps):
    for morceau in corps.split(";"):
        if ":" not in morceau:
            continue
        propriete, valeur = morceau.split(":", 1)
        propriete = propriete.strip()
        if not propriete.startswith("--"):
            propriete = propriete.lower()
        yield propriete, valeur.strip()


def _prefixer(selecteurs):
    out = []
    for sel in selecteurs.split(","):
        sel = sel.strip()
        if not sel:
            continue
        if sel in (":root", "html"):
            out.append(".theme-sombre")
        elif sel.startswith("html"):
            out.append(".theme-sombre" + sel[4:])
        else:
            out.append(".theme-sombre " + sel)
    return ",\n".join(out)


def _regles(css, convertir=True):
    """Regles sombres d'une feuille : (generees, manuelles)."""
    generees, manuelles = [], []
    for prelude, corps in _blocs(_sans_commentaires(css)):
        if prelude.startswith("@"):
            if "prefers-color-scheme" in prelude and "dark" in prelude:
                for p2, c2 in _blocs(corps):
                    decl = "\n".join(
                        f"  {p}: {v};" for p, v in _declarations(c2) if p and v
                    )
                    if decl:
                        manuelles.append(f"{_prefixer(p2)} {{\n{decl}\n}}")
            elif prelude.startswith("@media") or prelude.startswith("@supports"):
                g, m = _regles(corps, convertir)
                if g:
                    generees.append(prelude + " {\n" + "\n\n".join(g) + "\n}")
                manuelles += m
            continue
        if prelude.startswith(".theme-sombre"):
            # Regle sombre deja ecrite a la main dans la source : reprise telle
            # quelle (la source l'applique deja ; on la garde ici pour qu'elle
            # passe apres les regles generees).
            continue
        if not convertir:
            continue
        decl = []
        for propriete, valeur in _declarations(corps):
            nouvelle = convertir_declaration(propriete, valeur)
            if nouvelle is not None and nouvelle != valeur:
                decl.append(f"  {propriete}: {nouvelle};")
        if decl:
            generees.append(f"{_prefixer(prelude)} {{\n" + "\n".join(decl) + "\n}")
    return generees, manuelles


def _styles_gabarit(texte):
    for m in re.finditer(r"<style[^>]*>(.*?)</style>", texte, flags=re.S):
        bloc = m.group(1)
        # Le contenu genere par Django ({{ ... }}) n'est pas du CSS lisible.
        bloc = re.sub(r"\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\}", "", bloc, flags=re.S)
        yield bloc


def _echapper_attribut(valeur):
    """Valeur d'attribut HTML -> chaine CSS entre guillemets (selecteur exact)."""
    return (
        '"'
        + valeur.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\a ")
        + '"'
    )


def regles_styles_en_ligne():
    """Attributs style="..." colores des gabarits : une regle par valeur
    exacte (selecteur [style="..."]), en !important pour passer devant le
    style en ligne."""
    vus, regles = set(), []
    for dossier in GABARITS:
        for f in sorted((RACINE / dossier).rglob("*.html")):
            texte = f.read_text(encoding="utf-8")
            for m in re.finditer(r'style="([^"]*)"', texte, flags=re.S):
                valeur = m.group(1)
                if "{{" in valeur or "{%" in valeur or valeur in vus:
                    continue
                vus.add(valeur)
                decl = []
                for propriete, v in _declarations(valeur):
                    nouvelle = convertir_declaration(
                        propriete, v.replace("!important", "").strip()
                    )
                    if nouvelle is not None and nouvelle != v:
                        decl.append(f"  {propriete}: {nouvelle} !important;")
                if decl:
                    regles.append(
                        f".theme-sombre [style={_echapper_attribut(valeur)}] {{\n"
                        + "\n".join(decl)
                        + "\n}"
                    )
    return regles


def sources():
    """[(nom, css)] dans un ordre stable."""
    out = []
    for chemin in SOURCES_CSS:
        out.append((chemin, (RACINE / chemin).read_text(encoding="utf-8")))
    for dossier in GABARITS:
        for f in sorted((RACINE / dossier).rglob("*.html")):
            rel = str(f.relative_to(RACINE))
            if rel in EXCLUS:
                continue
            blocs = list(_styles_gabarit(f.read_text(encoding="utf-8")))
            if blocs:
                out.append((rel, "\n".join(blocs)))
    return out


def generer():
    morceaux = [
        "/* FICHIER GENERE par envergo/nitrates/scripts/generer_theme_sombre.py",
        "   (dark mode de l'admin, #720). Ne pas modifier a la main : changer",
        "   les CSS sources (ou les regles manuelles de theme_sombre_manuel.css)",
        "   puis relancer le script. */",
        "",
    ]
    manuelles_toutes = []
    for nom, css in sources():
        generees, manuelles = _regles(css)
        if generees:
            morceaux.append(f"/* ── {nom} ── */\n")
            morceaux.append("\n\n".join(generees))
            morceaux.append("")
        manuelles_toutes += manuelles
    en_ligne = regles_styles_en_ligne()
    if en_ligne:
        morceaux.append(
            "/* ── Styles en ligne des gabarits (attribut style exact) ── */\n"
        )
        morceaux.append("\n\n".join(en_ligne))
        morceaux.append("")
    if manuelles_toutes:
        morceaux.append(
            "/* ── Regles sombres ecrites a la main dans les sources ── */\n"
        )
        morceaux.append("\n\n".join(manuelles_toutes))
        morceaux.append("")
    return "\n".join(morceaux)


if __name__ == "__main__":
    SORTIE.write_text(generer(), encoding="utf-8")
    print(f"{SORTIE.relative_to(RACINE.parent)} : {SORTIE.stat().st_size} octets")
