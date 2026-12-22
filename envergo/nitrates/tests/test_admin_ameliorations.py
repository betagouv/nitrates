"""Améliorations de l'admin (#713 et sous-tickets)."""

import json
import shutil

import pytest

from envergo.nitrates.models import DecisionTree
from envergo.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

LISTE_ARBRES = "/admin/nitrates/decisiontree/"


@pytest.fixture
def staff(client):
    user = UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


def _arbre(nom, statut, **kw):
    return DecisionTree.objects.create(
        name=nom, status=statut, contenu={}, scope=kw.pop("scope", "zar"), **kw
    )


# ─── #719 En-tête ────────────────────────────────────────────────────────────


def test_entete_cite_les_deux_ministeres(client, staff):
    html = client.get("/admin/").content.decode()
    assert "Administration · MTE · MAASA" in html
    assert "Min. Agriculture" not in html


# ─── #718 Liste des arbres ───────────────────────────────────────────────────


def _noms(client, url):
    return [t.name for t in client.get(url).context["cl"].result_list]


def test_liste_arbres_sans_archives_par_defaut(client, staff):
    _arbre("Arbre brouillon", DecisionTree.STATUS_DRAFT, region_code="44")
    _arbre("Arbre archivé", DecisionTree.STATUS_ARCHIVE, region_code="44")
    noms = _noms(client, LISTE_ARBRES)
    assert "Arbre brouillon" in noms
    assert "Arbre archivé" not in noms
    assert "Arbre archivé" in _noms(client, LISTE_ARBRES + "?statut=tout")
    assert _noms(client, LISTE_ARBRES + "?statut=archive") == ["Arbre archivé"]


def test_liste_arbres_boutons_groupes(client, staff):
    _arbre("Arbre brouillon", DecisionTree.STATUS_DRAFT, region_code="44")
    html = client.get(LISTE_ARBRES).content.decode()
    assert 'class="nitrates-actions-ligne"' in html
    assert "ZAR GE" in html


# ─── #717 Accès rapide de l'éditeur d'arbre ──────────────────────────────────


ARBRE_MINI = """\
metadata:
  version: "0.0.1-test"
arbre:
  noeud:
    type_noeud: "catalogue"
    id: "n_root"
    champ: "en_zv"
    source: "sig"
    branches:
      - valeur: true
        regle:
          id: "r_ok"
          type: "interdiction"
          code_prescription: ["pc11"]
"""


@pytest.fixture
def pan_zar(make_active_tree):
    pan = make_active_tree(ARBRE_MINI, name="PAN test")
    pan.scope = "national"
    pan.save()
    zar = DecisionTree.objects.create(
        name="ZAR Grand Est",
        status=DecisionTree.STATUS_ACTIVE,
        scope="zar",
        region_code="44",
        contenu=pan.contenu,
        contenu_yaml_brut=pan.contenu_yaml_brut,
    )
    return pan, zar


def test_barre_editeur_menu_arbres_actifs_et_pc(client, staff, pan_zar):
    pan, zar = pan_zar
    html = client.get(f"/admin/nitrates/arbre-decision/?tree_id={zar.pk}").content
    html = html.decode()
    assert "Arbres actifs ▾" in html
    assert f'href="/admin/nitrates/arbre-decision/?tree_id={pan.pk}"' in html
    assert (
        f'href="/admin/nitrates/arbre-decision/?tree_id={zar.pk}"\n'
        '                   aria-current="page"'
    ) in html
    assert 'href="/admin/nitrates/codeprescription/"' in html
    assert ">KPI<" not in html


# ─── #716 PC cliquables dans les arbres ──────────────────────────────────────


@pytest.mark.urls("config.urls_nitrates")
def test_filtre_liens_pc_chaine_et_liste():
    from envergo.nitrates.templatetags.yaml_admin_extras import lien_pc, liens_pc

    html = liens_pc(["pc5", "pc15"])
    assert html.count('class="yaml-tree__pc-lien"') == 2
    assert 'href="/admin/nitrates/pc/pc5/"' in html
    assert 'data-pc-apercu="pc15"' in html
    assert 'target="_blank"' in html
    assert liens_pc("pc4").count("<a ") == 1
    assert liens_pc(None) == ""
    assert "&lt;" in lien_pc("<x>")


def test_redirection_pc_par_identifiant(client, staff):
    from envergo.nitrates.models import CodePrescription

    pc = CodePrescription.objects.get(identifiant="pc11")
    r = client.get("/admin/nitrates/pc/pc11/")
    assert r.status_code == 302
    assert r.url == f"/admin/nitrates/codeprescription/{pc.pk}/change/"
    r = client.get("/admin/nitrates/pc/pc_inconnue/")
    assert r.url == "/admin/nitrates/codeprescription/?q=pc_inconnue"


def test_redirection_pc_reservee_au_staff(client):
    r = client.get("/admin/nitrates/pc/pc11/")
    assert r.status_code == 302 and "/admin/nitrates/codeprescription/" not in r.url


def test_arbre_affiche_les_pc_en_liens(client, staff, pan_zar):
    pan, _ = pan_zar
    html = client.get(f"/admin/nitrates/arbre-decision/?tree_id={pan.pk}").content
    html = html.decode()
    assert 'href="/admin/nitrates/pc/pc11/"' in html
    assert "nitrates_admin/pc_apercu.js" in html


# ─── #714 Comparer deux PC ───────────────────────────────────────────────────


def _p(texte):
    return {"type": "paragraphe", "data": {"texte": texte}}


def test_comparaison_aligne_et_colore():
    from envergo.nitrates.comparaison_pc import lignes, resume

    gauche = [
        {"type": "titre_paragraphe", "data": {"texte": "Le plafond"}},
        _p("70 kg d'azote par hectare au total."),
        _p("Phrase seulement a gauche, rien a voir."),
    ]
    droite = [
        {"type": "titre_paragraphe", "data": {"texte": "Le plafond"}},
        _p("30 kg d'azote par hectare au total."),
        {"type": "liste", "data": {"items": [{"texte": "puce ajoutee"}]}},
    ]
    lg = lignes(gauche, droite)
    genres = [x["genre"] for x in lg]
    assert genres[0] == "egal"
    modif = next(x for x in lg if x["genre"] == "modif")
    assert "<del>70</del>" in modif["gauche"]["html"]
    assert "<ins>30</ins>" in modif["droite"]["html"]
    ajout = [x for x in lg if x["genre"] == "ajout"]
    assert ajout and ajout[-1]["gauche"] is None
    assert ajout[-1]["droite"]["genre"] == "item"
    r = resume(lg)
    assert r["modif"] == 1 and r["retrait"] == 1 and not r["identiques"]


@pytest.mark.parametrize(
    "avant,apres",
    [
        ("Le plafond", "Le plafond TEST"),
        ("type 0", "type 0 et une longue suite ecrite au bout de la puce"),
        ("Le plafond", "TEST Le plafond"),
        ("Le plafond", "Le TEST plafond"),
    ],
)
def test_comparaison_ajout_dans_un_texte_court_reste_sur_sa_ligne(avant, apres):
    """Ecrire au bout d'un titre ou d'une puce courte : une ligne modifiee en
    face de l'original, pas un retrait d'un cote et un ajout plus loin."""
    from envergo.nitrates.comparaison_pc import lignes

    def contenu(titre, puce):
        return [
            {"type": "titre_paragraphe", "data": {"texte": titre}},
            _p("Tous les apports suivants :"),
            {"type": "liste", "data": {"items": [{"texte": puce}, {"texte": "II"}]}},
        ]

    for gauche, droite in (
        (contenu(apres, "type 0"), contenu(avant, "type 0")),
        (contenu("Le plafond", apres), contenu("Le plafond", avant)),
    ):
        lg = lignes(gauche, droite)
        assert [x["genre"] for x in lg].count("modif") == 1
        assert {x["genre"] for x in lg} == {"egal", "modif"}


def test_comparaison_echappe_le_html():
    from envergo.nitrates.comparaison_pc import lignes

    lg = lignes([_p("<script>a</script>")], [_p("<script>b</script>")])
    html = lg[0]["gauche"]["html"] + lg[0]["droite"]["html"]
    assert "<script>" not in html


@pytest.mark.urls("config.urls_nitrates")
def test_vue_comparer_lecture_seule_et_contenu_en_cours(client, staff):
    from envergo.nitrates.models import CodePrescription

    a = CodePrescription.objects.get(identifiant="pc11")
    b = CodePrescription.objects.get(identifiant="pc11_ge")
    avant = (a.blocs, b.blocs)
    r = client.get("/admin/nitrates/pc-comparer/", {"a": a.pk, "b": "pc11_ge"})
    assert r.status_code == 200
    html = r.content.decode()
    assert "PC11_GE" in html and "lecture seule" in html
    assert "version enregistrée" in html
    r = client.post(
        "/admin/nitrates/pc-comparer/",
        {"a": "pc11", "b": "pc11_ge", "blocs": json.dumps([_p("Texte en cours")])},
    )
    html = r.content.decode()
    assert "Texte en cours" in html and "non enregistrées" in html
    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.blocs, b.blocs) == avant
    assert (
        client.get("/admin/nitrates/pc-comparer/", {"a": "pc11", "b": "x"}).status_code
        == 404
    )


@pytest.mark.urls("config.urls_nitrates")
def test_vue_comparer_reservee_au_staff(client):
    r = client.get("/admin/nitrates/pc-comparer/", {"a": "pc11", "b": "pc11_ge"})
    assert r.status_code == 302


def test_fiche_pc_propose_la_comparaison(client, staff):
    from envergo.nitrates.models import CodePrescription

    pc = CodePrescription.objects.get(identifiant="pc11")
    html = client.get(
        f"/admin/nitrates/codeprescription/{pc.pk}/change/?comparer=pc11_ge"
    ).content.decode()
    assert "⇆ Comparer avec…" in html
    assert '<option value="pc11_ge">' in html
    assert '<option value="pc11">' not in html
    assert 'data-initiale="pc11_ge"' in html


# ─── #715 Suppression d'une PC qui nettoie les arbres ────────────────────────

CONTENU_PC = {
    "arbre": {
        "noeud": {
            "id": "n_root",
            "type_noeud": "catalogue",
            "champ": "en_zv",
            "branches": [
                {
                    "valeur": "a",
                    "regle": {"id": "r_seule", "type": "x", "code_prescription": "pcx"},
                },
                {
                    "valeur": "b",
                    "regle": {
                        "id": "r_liste",
                        "type": "x",
                        "code_prescription": ["pc1", "pcx"],
                        "parametres": {"code_prescription": "pcx", "note": "n"},
                    },
                },
                {
                    "valeur": "c",
                    "renvoi_vers": "r_liste",
                    "patch": {"code_prescription": {"pc1": "pcx"}},
                },
                {
                    "valeur": "d",
                    "renvoi_vers": "r_seule",
                    "patch": {"code_prescription": {"pcx": "pc2", "pc3": "pc4"}},
                },
            ],
        }
    }
}


def test_emplacements_et_retrait():
    import copy

    from envergo.nitrates.yaml_admin.suppression_pc import emplacements, retirer

    contenu = copy.deepcopy(CONTENU_PC)
    trouves = emplacements(contenu, "pcx")
    assert [e["quoi"] for e in trouves] == [
        "codes de la feuille",
        "codes de la feuille",
        "paramètres de la calculatrice",
        "remplacement d'un renvoi",
        "remplacement d'un renvoi",
    ]
    assert "affichera de nouveau pc1" in trouves[3]["note"]
    assert retirer(contenu, "pcx") == 5
    branches = contenu["arbre"]["noeud"]["branches"]
    assert "code_prescription" not in branches[0]["regle"]
    assert branches[1]["regle"]["code_prescription"] == ["pc1"]
    assert branches[1]["regle"]["parametres"] == {"note": "n"}
    assert "patch" not in branches[2]
    assert branches[3]["patch"] == {"code_prescription": {"pc3": "pc4"}}
    assert emplacements(contenu, "pcx") == []


def _pc_et_arbres(identifiant="pcx"):
    import copy

    from envergo.nitrates.models import CodePrescription
    from envergo.nitrates.yaml_admin.editor import _dump_yaml

    pc = CodePrescription.objects.create(identifiant=identifiant, mots_cles="test")
    arbres = {}
    for statut, region in (
        (DecisionTree.STATUS_ACTIVE, "44"),
        (DecisionTree.STATUS_DRAFT, "44"),
        (DecisionTree.STATUS_ARCHIVE, "44"),
    ):
        contenu = copy.deepcopy(CONTENU_PC)
        arbres[statut] = DecisionTree.objects.create(
            name=f"arbre {statut}",
            status=statut,
            scope="zar",
            region_code=region,
            contenu=contenu,
            contenu_yaml_brut=_dump_yaml(contenu),
        )
    return pc, arbres


def test_confirmation_liste_arbres_et_feuilles(client, staff):
    pc, arbres = _pc_et_arbres()
    html = client.get(f"/admin/nitrates/codeprescription/{pc.pk}/delete/").content
    html = html.decode()
    assert "Cette suppression va aussi modifier des arbres" in html
    assert "arbre active" in html and "arbre draft" in html
    assert "arbre archive" not in html
    assert "<code>r_seule</code>" in html


def test_suppression_retire_la_pc_des_arbres(client, staff):
    from envergo.nitrates.models import CodePrescription, DecisionTreeRevision

    pc, arbres = _pc_et_arbres()
    r = client.post(
        f"/admin/nitrates/codeprescription/{pc.pk}/delete/", {"post": "yes"}
    )
    assert r.status_code == 302
    assert not CodePrescription.objects.filter(identifiant="pcx").exists()
    for statut in (DecisionTree.STATUS_ACTIVE, DecisionTree.STATUS_DRAFT):
        t = arbres[statut]
        t.refresh_from_db()
        assert "pcx" not in str(t.contenu) and "pcx" not in t.contenu_yaml_brut
        rev = DecisionTreeRevision.objects.get(tree=t)
        assert "pcx" in str(rev.previous_contenu)
        assert "PC pcx supprimée" in rev.description
    archive = arbres[DecisionTree.STATUS_ARCHIVE]
    archive.refresh_from_db()
    assert "pcx" in str(archive.contenu)


def test_suppression_en_lot_retire_aussi(client, staff):
    pc, arbres = _pc_et_arbres()
    html = client.post(
        "/admin/nitrates/codeprescription/",
        {"action": "delete_selected", "_selected_action": [pc.pk]},
    ).content.decode()
    assert "Cette suppression va aussi modifier des arbres" in html
    client.post(
        "/admin/nitrates/codeprescription/",
        {"action": "delete_selected", "_selected_action": [pc.pk], "post": "yes"},
    )
    t = arbres[DecisionTree.STATUS_ACTIVE]
    t.refresh_from_db()
    assert "pcx" not in str(t.contenu)


# ─── #721 Données géographiques ──────────────────────────────────────────────


@pytest.mark.urls("config.urls_nitrates")
def test_page_geo_et_onglets(client, staff):
    for onglet in ("communes", "cartes", "departements"):
        r = client.get(f"/admin/nitrates/geo/?onglet={onglet}")
        assert r.status_code == 200
        assert "nitrates_admin/geo.js" in r.content.decode()
    html = client.get("/admin/nitrates/geo/").content.decode()
    assert "zone_mais_bretagne" in html
    assert "zone_vulnerable_nitrates" not in html.split('id="geo-config"')[0]


@pytest.mark.urls("config.urls_nitrates")
def test_geo_tout_le_zonage(client, staff):
    """Un zonage sur plusieurs regions (note 5) s'affiche d'un tenant :
    l'option « Tout le zonage » charge les departements ou il a des communes."""
    from envergo.nitrates.views_admin_geo import departements_du_zonage

    assert departements_du_zonage("zone_mais_bretagne") == ["22", "29", "35", "56"]
    montagne = departements_du_zonage("zone_montagne_d113_14")
    assert "64" in montagne and "29" not in montagne
    html = client.get("/admin/nitrates/geo/").content.decode()
    assert 'value="tout"' in html
    config = json.loads(
        html.split('id="geo-config" type="application/json">')[1].split("</script>")[0]
    )
    refs = {r["reference"]: r for r in config["references"]}
    assert refs["zone_note_5"]["zone_defaut"] == "tout"
    assert refs["zone_mais_bretagne"]["zone_defaut"] == "r53"
    assert refs["zone_mais_bretagne"]["departements"] == ["22", "29", "35", "56"]


@pytest.mark.urls("config.urls_nitrates")
def test_geo_reserve_au_staff(client):
    assert client.get("/admin/nitrates/geo/").status_code == 302
    r = client.post("/admin/nitrates/geo/communes/", {"reference": "zone_note_5"})
    assert r.status_code == 302


@pytest.mark.urls("config.urls_nitrates")
def test_geo_valeurs_communes_par_le_resolveur(client, staff):
    from envergo.nitrates.zonage_zones_mais_bretagne import zone_mais_bretagne

    zone_2 = "22001"
    r = client.post(
        "/admin/nitrates/geo/communes/",
        {
            "reference": "zone_mais_bretagne",
            "codes": f"{zone_2},75056",
            "departements": "22",
        },
    )
    data = r.json()
    assert data["valeurs"][zone_2] == str(zone_mais_bretagne(zone_2))
    assert data["valeurs"]["75056"] == "aucune"
    # Codes du CSV du departement 22 absents de la liste envoyee.
    assert data["source_hors_carte"]
    assert all(c.startswith("22") for c in data["source_hors_carte"])
    assert (
        client.post(
            "/admin/nitrates/geo/communes/", {"reference": "inconnue"}
        ).status_code
        == 404
    )


@pytest.mark.urls("config.urls_nitrates")
def test_geo_carte_geojson_et_zones(client, staff):
    from django.contrib.gis.geos import MultiPolygon, Polygon

    from envergo.geodata.models import Map, Zone

    carte = Map.objects.create(
        name="ZAR test", map_type="zone_action_renforcee", description="x"
    )
    poly = MultiPolygon(Polygon(((2, 48), (2.1, 48), (2.1, 48.1), (2, 48.1), (2, 48))))
    zone = Zone.objects.create(map=carte, geometry=poly, attributes={"nom": "Z1"})
    data = client.get(f"/admin/nitrates/geo/carte/{carte.pk}/geojson/?zoom=8").json()
    assert data["features"][0]["properties"]["attributs"] == {"nom": "Z1"}
    vide = client.get(
        f"/admin/nitrates/geo/carte/{carte.pk}/geojson/?bbox=10,40,11,41&zoom=8"
    ).json()
    assert vide["features"] == []
    zones = client.get(f"/admin/nitrates/geo/carte/{carte.pk}/zones/").json()
    assert zones["total"] == 1 and zones["zones"][0]["id"] == zone.pk
    assert zones["emprise"][0] == pytest.approx(2)
    assert client.get("/admin/nitrates/geo/carte/999999/zones/").status_code == 404


@pytest.mark.urls("config.urls_nitrates")
def test_geo_departements(client, staff):
    data = client.get("/admin/nitrates/geo/departements/").json()
    assert data["type"] == "FeatureCollection"


# ─── #720 Dark mode ──────────────────────────────────────────────────────────


def _generateur():
    import importlib.util
    from pathlib import Path

    chemin = Path(__file__).resolve().parents[1] / "scripts" / "generer_theme_sombre.py"
    spec = importlib.util.spec_from_file_location("generer_theme_sombre", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_theme_sombre_a_jour():
    """La feuille sombre est generee depuis les CSS de l'admin : la relancer
    apres toute modification (python envergo/nitrates/scripts/generer_theme_sombre.py).
    """
    g = _generateur()
    assert g.SORTIE.read_text(encoding="utf-8") == g.generer()


def test_theme_sombre_conversions():
    import colorsys

    g = _generateur()

    def clarte(c):
        r, gg, b, _ = g._lire(c)
        return colorsys.rgb_to_hls(r, gg, b)[1]

    assert clarte(g.convertir_declaration("background", "#fff")) < 0.2
    assert clarte(g.convertir_declaration("background-color", "#e8f5e9")) < 0.25
    assert clarte(g.convertir_declaration("color", "#333")) > 0.6
    assert clarte(g.convertir_declaration("color", "#6a6af4")) >= 0.69
    assert g.convertir_declaration("color", "#fff") == "#fff"
    assert g.convertir_declaration("--tag-bg-x", "#e3f2fd") != "#e3f2fd"
    assert g.convertir_declaration("margin", "0 auto") is None
    assert g.convertir_declaration("box-shadow", "0 1px 2px #000") is None
    css = g._regles(".a { color: #222; margin: 0 } .theme-sombre .b { color: red }")
    assert css[0] == [".theme-sombre .a {\n  color: #dddddd;\n}"]


def test_theme_charge_partout(client, staff, pan_zar):
    pan, _ = pan_zar
    for url in ("/admin/", f"/admin/nitrates/arbre-decision/?tree_id={pan.pk}"):
        html = client.get(url).content.decode()
        assert "nitrates_admin/theme.js" in html
        assert "nitrates_admin/theme_sombre.css" in html
    html = client.get(f"/admin/nitrates/arbre-decision/?tree_id={pan.pk}").content
    assert b"data-theme-bascule" in html


# ─── Export GeoPackage des cartes SIG ───────────────────────────────────────


@pytest.mark.urls("config.urls_nitrates")
def test_export_sig_reserve_au_staff(client):
    assert client.get("/admin/nitrates/geo/cartes/export.gpkg").status_code == 302
    assert client.get("/admin/nitrates/geo/carte/1/export.gpkg").status_code == 302


@pytest.mark.urls("config.urls_nitrates")
def test_export_sig_carte_introuvable(client, staff):
    assert client.get("/admin/nitrates/geo/carte/999999/export.gpkg").status_code == 404


ATTRIBUTS_PIEGES = {
    "CdEuBassin": "FRG",
    "millesime": "2026.2",
    "nb_features_source": 2,
    "fusionne": True,
    "geom": "attribut homonyme",
    "cle 'piegee\"": "x'); DROP TABLE geodata_zone; --",
}


def _carte_zv():
    from envergo.geodata.tests.factories import MapFactory, ZoneFactory

    carte = MapFactory(name="ZV nitrates — national", version="2026.2", zones=[])
    zone = ZoneFactory(map=carte, attributes=ATTRIBUTS_PIEGES)
    return carte, zone


def test_export_sig_requete_attributs_types_et_echappes():
    """La requete passee a ogr2ogr : une colonne par attribut, nombres et
    booleens types, cles piegees (guillemets, nom reserve) echappees,
    geometrie identique a la base."""
    from django.db import connection

    from envergo.nitrates.export_sig import requete_carte

    carte, zone = _carte_zv()
    with connection.cursor() as cur:
        cur.execute(requete_carte(carte.pk))
        noms = [c.name for c in cur.description]
        (ligne,) = cur.fetchall()
    p = dict(zip(noms, ligne))
    assert p["zone_id"] == zone.pk
    assert p["CdEuBassin"] == "FRG" and p["millesime"] == "2026.2"
    assert p["nb_features_source"] == 2.0 and p["fusionne"] is True
    assert p["attr_geom"] == "attribut homonyme"
    assert p["cle 'piegee\""] == "x'); DROP TABLE geodata_zone; --"
    assert p["surface_km2"] > 0
    assert "geom" in noms


@pytest.mark.skipif(not shutil.which("ogr2ogr"), reason="ogr2ogr (GDAL) absent")
@pytest.mark.urls("config.urls_nitrates")
def test_export_sig_gpkg_par_ogr2ogr(client, staff, tmp_path):
    """Le vrai ogr2ogr ecrit un GeoPackage telechargeable : une couche par
    carte, en WGS 84, colonnes typees.

    ogr2ogr lit la base par sa propre connexion et ne voit pas les lignes du
    test (transaction non commitee) : la couche est vide, mais son schema
    vient de la requete. Pas de transaction=True, qui viderait la base de
    test reutilisee (--reuse-db) et les donnees des migrations."""
    import fiona

    carte, _ = _carte_zv()
    r = client.get(f"/admin/nitrates/geo/carte/{carte.pk}/export.gpkg")
    assert r.status_code == 200
    assert r["Content-Type"] == "application/geopackage+sqlite3"
    assert 'filename="zv_nitrates_national_2026_2_' in r["Content-Disposition"]
    chemin = tmp_path / "carte.gpkg"
    chemin.write_bytes(b"".join(r.streaming_content))
    couche = f"carte_{carte.pk}_zv_nitrates_national_2026_2"
    assert fiona.listlayers(chemin) == [couche]
    with fiona.open(chemin, layer=couche) as src:
        assert src.crs.to_epsg() == 4326
        assert src.schema["geometry"] == "MultiPolygon"
        types = dict(src.schema["properties"])
    assert types["nb_features_source"] == "float"
    assert types["fusionne"] == "bool"
    assert {"zone_id", "surface_km2", "attr_geom", "cle 'piegee\""} <= set(types)

    r = client.get("/admin/nitrates/geo/cartes/export.gpkg")
    assert r.status_code == 200
    chemin = tmp_path / "toutes.gpkg"
    chemin.write_bytes(b"".join(r.streaming_content))
    assert couche in fiona.listlayers(chemin)


@pytest.mark.urls("config.urls_nitrates")
def test_page_geo_boutons_export(client, staff):
    html = client.get("/admin/nitrates/geo/?onglet=cartes").content.decode()
    assert "/admin/nitrates/geo/cartes/export.gpkg" in html
