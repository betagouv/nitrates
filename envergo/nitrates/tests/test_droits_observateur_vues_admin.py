"""Droits de l'observateur externe sur les vues d'admin maison (refs #705).

Trois profils :
  - observateur externe (groupe `external_observator`) ;
  - staff interne SANS groupe ni permission Django (cas de la plupart des
    comptes internes : ils doivent garder tous leurs droits) ;
  - superuser.

Validation des branches : l'observateur consulte et depose une action de
validation, mais ne cree, ne modifie ni ne supprime de ligne.
Arbres : l'observateur ne renomme et ne verrouille que ses propres brouillons.
"""

import io

import pytest
from django.contrib import admin
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from envergo.nitrates.models import (
    BrancheValidation,
    BrancheValidationAction,
    DecisionTree,
    DepartementOuverture,
)
from envergo.nitrates.permissions import (
    EXTERNAL_OBSERVATOR_GROUP,
    can_manage_validation,
)
from envergo.users.tests.factories import UserFactory

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def media_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path / "media")


@pytest.fixture
def observateur(db):
    groupe, _ = Group.objects.get_or_create(name=EXTERNAL_OBSERVATOR_GROUP)
    u = UserFactory(is_staff=True, is_superuser=False)
    u.groups.add(groupe)
    return u


@pytest.fixture
def autre_observateur(db):
    groupe, _ = Group.objects.get_or_create(name=EXTERNAL_OBSERVATOR_GROUP)
    u = UserFactory(is_staff=True, is_superuser=False)
    u.groups.add(groupe)
    return u


@pytest.fixture
def interne(db):
    """Staff interne sans aucun groupe ni permission Django."""
    u = UserFactory(is_staff=True, is_superuser=False)
    assert not u.groups.exists()
    assert not u.user_permissions.exists()
    return u


@pytest.fixture
def superuser(db):
    return UserFactory(is_staff=True, is_superuser=True)


@pytest.fixture(params=["interne", "superuser"])
def gestionnaire(request):
    """Profils qui gardent la gestion complete des lignes de validation."""
    return request.getfixturevalue(request.param)


@pytest.fixture
def branche(db):
    return BrancheValidation.objects.create(
        chemin_yaml="n_zvn/q/r_pan",
        regle_id="r_pan",
        ordre=1,
        url_simulateur="https://exemple.test/avant",
    )


def _url(nom, pk=None):
    kwargs = {"pk": pk} if pk else {}
    return reverse(f"nitrates_admin_validation_{nom}", kwargs=kwargs)


def _png(nom):
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, format="PNG")
    return SimpleUploadedFile(nom, buf.getvalue(), content_type="image/png")


UPLOADS = [
    ("upload_miro", "screenshot_miro"),
    ("upload_yaml_viewer", "screenshot_yaml_viewer"),
    ("upload_yaml_form", "screenshot_yaml_form"),
    ("upload_playwright", "screenshot_playwright"),
]


# ---------------------------------------------------------------------------
# Regle can_manage_validation
# ---------------------------------------------------------------------------


def test_regle_can_manage_validation(observateur, interne, superuser):
    assert can_manage_validation(observateur) is False
    assert can_manage_validation(interne) is True
    assert can_manage_validation(superuser) is True
    assert can_manage_validation(UserFactory(is_staff=False)) is False
    assert can_manage_validation(UserFactory(is_staff=True, is_active=False)) is False


# ---------------------------------------------------------------------------
# Validation : observateur
# ---------------------------------------------------------------------------


def test_observateur_create_get_refuse(client, observateur):
    client.force_login(observateur)
    assert client.get(_url("create")).status_code == 403


def test_observateur_create_post_refuse(client, observateur, branche):
    client.force_login(observateur)
    response = client.post(_url("create"), {"chemin_yaml": "n_zvn/q/r_neuve"})
    assert response.status_code == 403
    assert BrancheValidation.objects.count() == 1


def test_observateur_delete_refuse(client, observateur, branche):
    client.force_login(observateur)
    assert client.post(_url("delete", branche.pk)).status_code == 403
    assert BrancheValidation.objects.filter(pk=branche.pk).exists()


def test_observateur_edit_meta_refuse(client, observateur, branche):
    client.force_login(observateur)
    response = client.post(
        _url("edit_meta", branche.pk),
        {"url_simulateur": "https://exemple.test/apres", "note_verif": "x"},
    )
    assert response.status_code == 403
    branche.refresh_from_db()
    assert branche.url_simulateur == "https://exemple.test/avant"
    assert branche.note_verif == ""


@pytest.mark.parametrize("vue,champ", UPLOADS)
def test_observateur_upload_refuse(client, observateur, branche, vue, champ):
    client.force_login(observateur)
    response = client.post(_url(vue, branche.pk), {champ: _png("x.png")})
    assert response.status_code == 403
    branche.refresh_from_db()
    assert not getattr(branche, champ)


def test_observateur_refuse_avant_lecture_de_l_objet(client, observateur):
    """Le droit est verifie avant la lecture : 403 et non 404 sur un pk absent."""
    client.force_login(observateur)
    assert client.post(_url("delete", 999999)).status_code == 403
    assert client.post(_url("edit_meta", 999999)).status_code == 403


def test_observateur_depose_toujours_un_statut(client, observateur, branche):
    client.force_login(observateur)
    response = client.post(
        _url("set_statut", branche.pk),
        {"statut": BrancheValidation.STATUT_VALIDE, "commentaire": "OK"},
    )
    assert response.status_code == 302
    action = BrancheValidationAction.objects.get(branche=branche)
    assert action.user == observateur
    assert action.commentaire == "OK"
    branche.refresh_from_db()
    assert branche.statut == BrancheValidation.STATUT_VALIDE


def test_observateur_consulte_index_sans_boutons_de_gestion(
    client, observateur, branche
):
    client.force_login(observateur)
    response = client.get(_url("index"))
    assert response.status_code == 200
    html = response.content.decode()
    assert _url("create") not in html
    assert _url("delete", branche.pk) not in html
    assert _url("detail", branche.pk) in html


def test_observateur_consulte_detail_sans_formulaires_d_edition(
    client, observateur, branche
):
    branche.flag_verif = True
    branche.note_verif = "à regarder"
    branche.save()
    client.force_login(observateur)
    response = client.get(_url("detail", branche.pk))
    assert response.status_code == 200
    html = response.content.decode()
    # Formulaire de statut conservé.
    assert _url("set_statut", branche.pk) in html
    # Aucun formulaire d'édition ni de téléversement.
    assert _url("edit_meta", branche.pk) not in html
    for vue, _champ in UPLOADS:
        assert _url(vue, branche.pk) not in html
    assert '<input type="file"' not in html
    # Le contenu reste lisible.
    assert "à regarder" in html


# ---------------------------------------------------------------------------
# Validation : staff interne sans groupe, superuser (non-regression)
# ---------------------------------------------------------------------------


def test_gestionnaire_create(client, gestionnaire):
    client.force_login(gestionnaire)
    assert client.get(_url("create")).status_code == 200
    response = client.post(_url("create"), {"chemin_yaml": "n_zvn/q/r_neuve"})
    assert response.status_code == 302
    assert BrancheValidation.objects.filter(chemin_yaml="n_zvn/q/r_neuve").exists()


def test_gestionnaire_delete(client, gestionnaire, branche):
    client.force_login(gestionnaire)
    assert client.post(_url("delete", branche.pk)).status_code == 302
    assert not BrancheValidation.objects.filter(pk=branche.pk).exists()


def test_gestionnaire_edit_meta(client, gestionnaire, branche):
    client.force_login(gestionnaire)
    response = client.post(
        _url("edit_meta", branche.pk), {"url_simulateur": "https://exemple.test/apres"}
    )
    assert response.status_code == 302
    branche.refresh_from_db()
    assert branche.url_simulateur == "https://exemple.test/apres"


@pytest.mark.parametrize("vue,champ", UPLOADS)
def test_gestionnaire_upload(client, gestionnaire, branche, vue, champ):
    client.force_login(gestionnaire)
    response = client.post(_url(vue, branche.pk), {champ: _png("x.png")})
    assert response.status_code == 302
    branche.refresh_from_db()
    assert getattr(branche, champ)


def test_gestionnaire_set_statut(client, gestionnaire, branche):
    client.force_login(gestionnaire)
    response = client.post(
        _url("set_statut", branche.pk), {"statut": BrancheValidation.STATUT_VALIDE}
    )
    assert response.status_code == 302
    assert BrancheValidationAction.objects.filter(branche=branche).count() == 1


def test_gestionnaire_voit_les_boutons_de_gestion(client, gestionnaire, branche):
    client.force_login(gestionnaire)
    index = client.get(_url("index")).content.decode()
    assert _url("create") in index
    assert _url("delete", branche.pk) in index
    detail = client.get(_url("detail", branche.pk)).content.decode()
    assert _url("edit_meta", branche.pk) in detail
    for vue, _champ in UPLOADS:
        assert _url(vue, branche.pk) in detail


def test_gestionnaire_fragment_htmx_garde_les_formulaires(
    client, gestionnaire, branche
):
    client.force_login(gestionnaire)
    response = client.post(
        _url("edit_meta", branche.pk),
        {"url_simulateur": "https://exemple.test/apres", "col": "simulateur"},
        HTTP_HX_REQUEST="true",
    )
    assert response.status_code == 200
    assert _url("edit_meta", branche.pk) in response.content.decode()


# ---------------------------------------------------------------------------
# Arbres : renommage
# ---------------------------------------------------------------------------


def _arbre(status, created_by, name):
    if status == DecisionTree.STATUS_ACTIVE:
        DecisionTree.objects.filter(status=DecisionTree.STATUS_ACTIVE).delete()
    return DecisionTree.objects.create(
        name=name,
        status=status,
        contenu={"arbre": {"noeud": {"id": "n_root"}}},
        contenu_yaml_brut="arbre:\n  noeud:\n    id: n_root\n",
        created_by=created_by,
    )


def _renommer(client, tree, nom):
    return client.post(
        reverse("nitrates_admin_yaml_rename_tree", kwargs={"pk": tree.pk}),
        {"name": nom},
    )


@pytest.mark.parametrize(
    "status", [DecisionTree.STATUS_ACTIVE, DecisionTree.STATUS_ARCHIVE]
)
def test_observateur_ne_renomme_pas_un_arbre_non_brouillon(client, observateur, status):
    tree = _arbre(status, observateur, "origine")
    client.force_login(observateur)
    assert _renommer(client, tree, "pirate").status_code == 403
    tree.refresh_from_db()
    assert tree.name == "origine"


def test_observateur_ne_renomme_pas_le_brouillon_d_un_autre(
    client, observateur, autre_observateur
):
    tree = _arbre(DecisionTree.STATUS_DRAFT, autre_observateur, "origine")
    client.force_login(observateur)
    assert _renommer(client, tree, "pirate").status_code == 403
    tree.refresh_from_db()
    assert tree.name == "origine"


def test_observateur_renomme_son_brouillon(client, observateur):
    tree = _arbre(DecisionTree.STATUS_DRAFT, observateur, "origine")
    client.force_login(observateur)
    assert _renommer(client, tree, "mon brouillon").status_code == 302
    tree.refresh_from_db()
    assert tree.name == "mon brouillon"


@pytest.mark.parametrize(
    "status", [DecisionTree.STATUS_ACTIVE, DecisionTree.STATUS_DRAFT]
)
def test_interne_renomme_tout_arbre(client, interne, observateur, status):
    tree = _arbre(status, observateur, "origine")
    client.force_login(interne)
    assert _renommer(client, tree, "renomme").status_code == 302
    tree.refresh_from_db()
    assert tree.name == "renomme"


# ---------------------------------------------------------------------------
# Arbres : verrou d'edition
# ---------------------------------------------------------------------------


def _ouvrir_en_edition(client, tree):
    return client.get(
        reverse("nitrates_admin_yaml_tree") + f"?tree_id={tree.pk}&mode=edition"
    )


def test_observateur_ne_verrouille_pas_le_brouillon_d_un_autre(
    client, observateur, autre_observateur
):
    tree = _arbre(DecisionTree.STATUS_DRAFT, autre_observateur, "brouillon")
    client.force_login(observateur)
    response = _ouvrir_en_edition(client, tree)
    assert response.status_code == 200
    assert response.context["mode"] == "lecture"
    assert response.context["edition_refusee"] is True
    tree.refresh_from_db()
    assert tree.locked_by_id is None


def test_observateur_ne_vole_pas_un_verrou_existant(
    client, observateur, autre_observateur
):
    tree = _arbre(DecisionTree.STATUS_DRAFT, autre_observateur, "brouillon")
    tree.acquire_lock(autre_observateur)
    client.force_login(observateur)
    _ouvrir_en_edition(client, tree)
    tree.refresh_from_db()
    assert tree.locked_by_id == autre_observateur.pk


def test_observateur_verrouille_son_brouillon(client, observateur):
    tree = _arbre(DecisionTree.STATUS_DRAFT, observateur, "brouillon")
    client.force_login(observateur)
    response = _ouvrir_en_edition(client, tree)
    assert response.context["mode"] == "edition"
    assert response.context["edition_refusee"] is False
    tree.refresh_from_db()
    assert tree.locked_by_id == observateur.pk


def test_interne_verrouille_le_brouillon_d_un_autre(client, interne, observateur):
    tree = _arbre(DecisionTree.STATUS_DRAFT, observateur, "brouillon")
    client.force_login(interne)
    response = _ouvrir_en_edition(client, tree)
    assert response.context["mode"] == "edition"
    tree.refresh_from_db()
    assert tree.locked_by_id == interne.pk


# ---------------------------------------------------------------------------
# Ouverture geographique : actions de masse de la liste d'admin
# ---------------------------------------------------------------------------

ACTIONS_OUVERTURE = [
    ("ouvrir_selection", "75", False),  # 75 fermé dans le jeu initial
    ("fermer_selection", "57", True),  # 57 ouvert dans le jeu initial
]


def _poster_action_ouverture(client, action, code):
    return client.post(
        reverse("admin:nitrates_departementouverture_changelist"),
        {
            "action": action,
            "_selected_action": [str(DepartementOuverture.objects.get(code=code).pk)],
        },
    )


def _est_ouvert(code):
    return DepartementOuverture.objects.get(code=code).est_ouvert


@pytest.mark.parametrize("action,code,etat_initial", ACTIONS_OUVERTURE)
def test_observateur_action_ouverture_sans_effet(
    client, observateur, action, code, etat_initial
):
    # Précondition : l'observateur consulte la liste (view_*), sans la modifier.
    assert observateur.has_perm("nitrates.view_departementouverture")
    assert not observateur.has_perm("nitrates.change_departementouverture")
    assert _est_ouvert(code) is etat_initial
    client.force_login(observateur)
    response = _poster_action_ouverture(client, action, code)
    assert response.status_code in (200, 302)
    assert _est_ouvert(code) is etat_initial


def test_observateur_liste_ouverture_sans_actions_de_masse(client, observateur):
    client.force_login(observateur)
    response = client.get(reverse("admin:nitrates_departementouverture_changelist"))
    assert response.status_code == 200
    html = response.content.decode()
    for action, _code, _etat in ACTIONS_OUVERTURE:
        assert action not in html


@pytest.mark.parametrize("action,code,etat_initial", ACTIONS_OUVERTURE)
def test_superuser_action_ouverture(client, superuser, action, code, etat_initial):
    assert _est_ouvert(code) is etat_initial
    client.force_login(superuser)
    response = _poster_action_ouverture(client, action, code)
    assert response.status_code == 302
    assert _est_ouvert(code) is not etat_initial


# Actions de masse volontairement ouvertes à tout compte qui consulte la
# liste, au format (classe d'admin, nom de l'action).
ACTIONS_SANS_PERMISSION_AUTORISEES = {
    # L'observateur clone un arbre pour créer son propre brouillon.
    ("DecisionTreeAdmin", "clone_to_draft"),
}


def _admins_nitrates():
    for model, model_admin in admin.site._registry.items():
        if model._meta.app_label == "nitrates" or type(
            model_admin
        ).__module__.startswith("envergo.nitrates."):
            yield model_admin


def test_actions_de_masse_nitrates_declarent_une_permission():
    """Toute action de masse d'un admin nitrates déclare `permissions=[...]`,
    sauf exception listée dans ACTIONS_SANS_PERMISSION_AUTORISEES."""
    vues, sans_permission = set(), []
    for model_admin in _admins_nitrates():
        nom_admin = type(model_admin).__name__
        for action in model_admin.actions or ():
            resolue = model_admin.get_action(action)
            assert resolue is not None, f"{nom_admin}.{action} introuvable"
            func, nom, _description = resolue
            vues.add((nom_admin, nom))
            if (nom_admin, nom) in ACTIONS_SANS_PERMISSION_AUTORISEES:
                continue
            if not getattr(func, "allowed_permissions", None):
                sans_permission.append(f"{nom_admin}.{nom}")
    # Le test porte bien sur les actions attendues.
    assert ("DepartementOuvertureAdmin", "ouvrir_selection") in vues
    assert ("DepartementOuvertureAdmin", "fermer_selection") in vues
    assert ACTIONS_SANS_PERMISSION_AUTORISEES <= vues
    assert sans_permission == []
