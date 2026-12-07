"""Mesure d'usage du simulateur public et tableau de bord KPI (#640), avis sur
la page stats publique (#674)."""

from datetime import timedelta

import pytest
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from envergo.geodata.models import Department
from envergo.nitrates import kpi, usage
from envergo.nitrates.models_ouverture import DepartementOuverture
from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.models_usage import MesureUsage
from envergo.users.models import User

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/133.0"
E = MesureUsage.Evenement


def navigateur(ip="203.0.113.7"):
    return Client(HTTP_USER_AGENT=UA, REMOTE_ADDR=ip)


def mesure(evenement, visiteur="a", **champs):
    return MesureUsage.objects.create(evenement=evenement, visiteur=visiteur, **champs)


# --- Empreintes -----------------------------------------------------------


def test_empreinte_ip_stable_et_sans_ip_en_clair(settings):
    settings.NITRATES_KPI_CLE_IP = "cle-de-test"
    e = usage.empreinte_ip("203.0.113.7")
    assert e == usage.empreinte_ip("203.0.113.7")
    assert len(e) == 16
    assert "203" not in e
    assert e != usage.empreinte_ip("203.0.113.8")


def test_empreinte_ip_depend_de_la_cle(settings):
    settings.NITRATES_KPI_CLE_IP = "cle-1"
    e1 = usage.empreinte_ip("203.0.113.7")
    settings.NITRATES_KPI_CLE_IP = "cle-2"
    assert usage.empreinte_ip("203.0.113.7") != e1


def test_empreinte_ipv6_ramenee_au_slash_64():
    a = usage.empreinte_ip("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
    b = usage.empreinte_ip("2001:db8:1:2:1111:2222:3333:4444")
    c = usage.empreinte_ip("2001:db8:1:3::1")
    assert a == b
    assert a != c


def test_ip_client_suit_la_cle_du_ratelimit(rf, settings):
    settings.RATELIMIT_IP_META_KEY = "HTTP_X_REAL_IP"
    req = rf.get("/", HTTP_X_REAL_IP="198.51.100.4", REMOTE_ADDR="10.0.0.1")
    assert usage.ip_client(req) == "198.51.100.4"


def test_empreinte_simulation_ignore_les_reponses_aux_qc():
    base = {
        "lat": "48.1",
        "lng": "6.2",
        "occupation_sol": "ble",
        "type_fertilisant": "I",
    }
    etape_qc = {**base, "irrigation": "oui", "code_insee": "88160"}
    autre_culture = {**base, "occupation_sol": "mais"}
    assert usage.empreinte_simulation(base) == usage.empreinte_simulation(etape_qc)
    assert usage.empreinte_simulation(base) != usage.empreinte_simulation(autre_culture)


@pytest.mark.parametrize(
    "code,dept", [("88160", "88"), ("97411", "974"), ("2A004", "2A"), ("", "")]
)
def test_departement_de_commune(code, dept):
    assert usage.departement_de_commune(code) == dept


@pytest.mark.parametrize(
    "ua",
    ["", "Googlebot/2.1", "curl/8.4", "python-requests/2.31", "Mozilla/5.0 Nuclei"],
)
def test_robots_ignores(rf, ua):
    req = rf.get("/", HTTP_USER_AGENT=ua)
    assert usage.enregistrer(req, E.VISITE) is None
    assert not MesureUsage.objects.exists()


def test_ip_equipe_marquee(rf, settings):
    settings.NITRATES_KPI_IPS_EQUIPE = ["176.157.138.0/24"]
    req = rf.get("/", HTTP_USER_AGENT=UA, REMOTE_ADDR="176.157.138.129")
    req.user = None
    assert usage.enregistrer(req, E.VISITE).equipe is True


def test_mesure_coupee(rf, settings):
    settings.NITRATES_KPI_ACTIF = False
    assert usage.enregistrer(rf.get("/", HTTP_USER_AGENT=UA), E.VISITE) is None


# --- Capture dans les vues ------------------------------------------------


def _paris():
    Department.objects.create(
        department="75",
        geometry=MultiPolygon(Polygon.from_bbox((2.2, 48.8, 2.5, 48.9))),
    )


def test_localisation_departement_ferme_comptee():
    _paris()
    r = navigateur().get("/simulateur/debug/?lng=2.35&lat=48.85&geo=1")
    assert r.json()["simulateur_ouvert"] is False
    m = MesureUsage.objects.get()
    assert (m.evenement, m.departement, m.region_code, m.ouvert) == (
        E.LOCALISATION,
        "75",
        "11",
        False,
    )
    assert m.visiteur == usage.empreinte_ip("203.0.113.7")


def test_localisation_simulateur_interne_non_comptee():
    _paris()
    navigateur().get("/simulateur/debug/?lng=2.35&lat=48.85")
    assert not MesureUsage.objects.exists()


def test_visite_racine_publique(settings):
    settings.NITRATES_ROOT_OUVERT = True
    assert navigateur().get("/").status_code == 200
    assert MesureUsage.objects.get().evenement == E.VISITE


def test_resultat_compte_avec_empreinte(settings):
    settings.NITRATES_ROOT_OUVERT = True
    # Simulation rendue sur `/` : le point doit être dans un département ouvert
    # (ouverture par département appliquée côté serveur, refs #705).
    _paris()
    DepartementOuverture.objects.filter(code="75").update(est_ouvert=True)
    r = navigateur().get(
        "/?lat=48.85&lng=2.35&code_insee=75056&occupation_sol=ble" "&type_fertilisant=I"
    )
    assert r.status_code == 200
    m = MesureUsage.objects.get(evenement=E.RESULTAT)
    assert m.departement == "75"
    assert m.simulation == usage.empreinte_simulation(
        {
            "lat": "48.85",
            "lng": "2.35",
            "occupation_sol": "ble",
            "type_fertilisant": "I",
        }
    )


# --- Calcul des indicateurs ----------------------------------------------


def mesure_le(evenement, visiteur, quand, **champs):
    m = mesure(evenement, visiteur, navigateur="nav1", **champs)
    MesureUsage.objects.filter(pk=m.pk).update(quand=quand)
    return m


def test_rapport_visites_simulations_entonnoir():
    t0 = timezone.now() - timedelta(hours=3)
    # visiteur a : visite, clic, 1 simulation en 3 pages (QC), puis une 2e
    mesure_le(E.VISITE, "a", t0, source="Campagne dreal-ge")
    mesure_le(E.LOCALISATION, "a", t0 + timedelta(minutes=1), ouvert=True)
    for k, (sim, qc) in enumerate(
        [("s1", True), ("s1", True), ("s1", False), ("s2", True)]
    ):
        mesure_le(
            E.RESULTAT,
            "a",
            t0 + timedelta(minutes=2 + k),
            simulation=sim,
            qc_en_attente=qc,
            departement="88",
            region_code="44",
            commune="88160",
        )
    # meme IP, 2 h plus tard : 2e visite
    mesure_le(E.VISITE, "a", t0 + timedelta(hours=2))
    # visiteur b : clic en departement ferme x2, sans simuler
    mesure_le(E.VISITE, "b", t0)
    for k in range(2):
        mesure_le(
            E.LOCALISATION,
            "b",
            t0 + timedelta(minutes=k),
            ouvert=False,
            departement="29",
            region_code="53",
        )
    # equipe : sortie des chiffres
    mesure_le(E.RESULTAT, "z", t0, simulation="s9", equipe=True)

    r = kpi.rapport("7")
    k = r["kpi"]
    assert (k["visites"], k["visiteurs"]) == (3, 2)
    assert (k["sims"], k["sims_abouties"], k["ips_sim"]) == (2, 1, 1)
    assert (k["communes"], k["depts"]) == (1, 1)
    assert (k["ip_fermes"], k["loc_fermes"]) == (1, 2)
    assert [e["valeur"] for e in r["entonnoir"]] == [3, 2, 1, 1]
    sources = {s["libelle"]: s for s in r["sources"]}
    assert sources["Campagne dreal-ge"]["avec_sim"] == 1
    assert sources["Accès direct ou favori"]["valeur"] == 2
    assert r["depts"][0]["libelle"] == "Vosges (88)"
    assert r["fermes"][0]["libelle"] == "Finistère (29)"
    assert r["fermes_regions"][0]["libelle"] == "Bretagne"
    assert r["sorties"][0]["sims"] == 1
    assert r["sims_brutes"] == 3
    assert kpi.rapport("7", avec_equipe=True)["kpi"]["sims"] == 3


def test_rapport_rafale_sortie_des_chiffres():
    t0 = timezone.now() - timedelta(hours=2)
    for n in range(kpi.SEUIL_RAFALE):
        mesure_le(
            E.RESULTAT,
            "coop",
            t0 + timedelta(minutes=n),
            simulation=f"s{n}",
            departement="54",
        )
    mesure_le(E.RESULTAT, "usager", t0, simulation="x", departement="54")
    r = kpi.rapport("7")
    assert r["kpi"]["sims"] == 1
    assert r["rafales"][0]["sims"] == kpi.SEUIL_RAFALE
    assert r["sims_brutes"] == kpi.SEUIL_RAFALE + 1


def test_rapport_delta_et_fenetre():
    maintenant = timezone.now()
    mesure_le(E.RESULTAT, "a", maintenant - timedelta(days=10), simulation="v")
    mesure_le(E.RESULTAT, "b", maintenant - timedelta(days=1), simulation="w")
    mesure_le(E.RESULTAT, "c", maintenant - timedelta(days=2), simulation="w")
    r = kpi.rapport("7")
    assert r["kpi"]["sims"] == 2
    assert r["deltas"]["sims"] == {"ecart": 1, "signe": "+", "sens": "up", "avant": 1}
    assert r["par_jour"] is True
    assert len(r["series"]) == 8
    assert kpi.rapport("tout")["kpi"]["sims"] == 3
    assert kpi.rapport("tout")["deltas"] == {}


def test_rapport_retours():
    _avis(5)
    _avis(2)
    RetourUtilisateur.objects.create(type="interet_region", region_code="53")
    RetourUtilisateur.objects.create(
        type="bug", commentaire="carte vide", contexte={"url": "https://x.fr/?lat=1"}
    )
    r = kpi.rapport("30")
    assert r["notes"]["n"] == 2
    assert r["notes"]["moy"] == 3.5
    assert r["notes_cumul"]["dist"][5] == 1
    assert [n["note"] for n in r["notes_basses"]] == [2]
    assert r["interet"][0]["region"] == "Bretagne"
    assert r["interet_regions"] == [("Bretagne", 1)]
    # le chemin seul, jamais la query string (coordonnees)
    assert r["bugs"][0]["page"] == "/"


def test_barres_geometrie():
    g = kpi.barres(
        [
            {"libelle": "a", "a": 3, "b": 2, "titre": ""},
            {"libelle": "b", "a": 0, "titre": ""},
        ]
    )
    assert g["graduations"][-1]["v"] >= 5
    assert g["barres"][0]["ha"] > 0 and g["barres"][0]["hb"] > 0
    assert g["barres"][1]["ha"] == 0
    assert kpi.barres([]) is None


def _avis(note, il_y_a_jours=0):
    r = RetourUtilisateur.objects.create(type="feedback", note=note)
    if il_y_a_jours:
        RetourUtilisateur.objects.filter(pk=r.pk).update(
            cree_le=timezone.now() - timedelta(il_y_a_jours)
        )
    return r


def test_avis_publics_cumul_et_par_mois():
    _avis(5)
    _avis(4)
    _avis(2, il_y_a_jours=70)
    RetourUtilisateur.objects.create(type="feedback", note=None)
    RetourUtilisateur.objects.create(type="bug", commentaire="x")
    avis = kpi.avis_publics()
    assert avis["nb"] == 3
    assert avis["moyenne"] == 3.7
    assert len(avis["mois"]) == 2
    assert avis["mois"][0].nb == 2
    assert avis["mois"][0].moyenne == 4.5


# --- Pages ----------------------------------------------------------------


@pytest.fixture
def staff_client():
    u = User.objects.create(
        email="kpi@test.local", is_staff=True, is_superuser=True, is_active=True
    )
    c = Client()
    c.force_login(u)
    return c


def test_page_kpi_staff(staff_client):
    mesure(E.LOCALISATION, "a", ouvert=False, departement="29", region_code="53")
    _avis(4)
    for periode in ("7", "30", "90", "tout"):
        r = staff_client.get(f"/admin/nitrates/kpi/?periode={periode}")
        assert r.status_code == 200
    html = r.content.decode()
    assert "Tableau de bord KPI" in html
    assert "Bretagne" in html
    assert "4,0 / 5" in html or "4.0 / 5" in html


def test_page_kpi_periode_invalide(staff_client):
    assert staff_client.get("/admin/nitrates/kpi/?periode=xx").status_code == 200


def test_page_kpi_refusee_aux_anonymes():
    r = Client().get("/admin/nitrates/kpi/")
    assert r.status_code in (302, 403)


def test_page_stats_publique_affiche_les_avis(client, monkeypatch):
    monkeypatch.setattr(
        "envergo.nitrates.views_stats.simulations_par_periode", lambda p: None
    )
    _avis(5)
    _avis(3)
    html = client.get("/stats/").content.decode()
    assert "Avis des utilisateurs" in html
    assert "sur 2 avis" in html


def test_page_stats_publique_sans_avis(client, monkeypatch):
    monkeypatch.setattr(
        "envergo.nitrates.views_stats.simulations_par_periode", lambda p: None
    )
    assert "Aucun avis pour le moment" in client.get("/stats/").content.decode()


# --- Purge ----------------------------------------------------------------


def test_purge_au_dela_de_la_retention(settings):
    settings.NITRATES_KPI_RETENTION_JOURS = 395
    vieux = mesure(E.VISITE, "vieux")
    MesureUsage.objects.filter(pk=vieux.pk).update(
        quand=timezone.now() - timedelta(400)
    )
    mesure(E.VISITE, "recent")
    call_command("purger_mesures_usage", "--dry-run")
    assert MesureUsage.objects.count() == 2
    call_command("purger_mesures_usage")
    assert list(MesureUsage.objects.values_list("visiteur", flat=True)) == ["recent"]


def test_nom_departement_repli_localflavor(staff_client):
    mesure(E.RESULTAT, "a", simulation="s1", departement="54", region_code="44")
    html = staff_client.get("/admin/nitrates/kpi/?periode=tout").content.decode()
    assert "Meurthe-et-Moselle (54)" in html


def test_page_kpi_export_pdf(staff_client):
    html = staff_client.get("/admin/nitrates/kpi/?periode=30").content.decode()
    assert 'id="kpi-export-pdf"' in html
    assert "data-kpi-date-export" in html
    assert "Exporté le" in html
    assert "@media print" in html
