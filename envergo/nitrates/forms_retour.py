"""Formulaire de validation des retours utilisateurs (#284/#287/#285).

Valide côté serveur les données postées par le front (encart d'avis,
signalement de bug, capture email région fermée) avant création du
RetourUtilisateur. RGPD : un email n'est gardé que si le consentement est
coché, sur un avis comme sur un bug ; un avis avec email perd tout contexte
autre que sa source (#645). Clés, types, contexte et charges d'injection sont
contrôlés en amont par la vue (retour_validation.py).
"""

from django import forms

from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.retour_validation import epurer_contexte_feedback


class RetourUtilisateurForm(forms.ModelForm):
    class Meta:
        model = RetourUtilisateur
        fields = (
            "type",
            "note",
            "commentaire",
            "email",
            "consentement_email",
            "region_code",
            "contexte",
        )

    def clean_note(self):
        note = self.cleaned_data.get("note")
        if note is not None and (note < 0 or note > 5):
            raise forms.ValidationError("La note doit être comprise entre 0 et 5.")
        return note

    def clean_commentaire(self):
        # Meme borne que le maxlength du front (champ bug, le plus long).
        commentaire = self.cleaned_data.get("commentaire") or ""
        if len(commentaire) > 4000:
            raise forms.ValidationError("Commentaire trop long (4 000 caractères).")
        return commentaire

    def clean_contexte(self):
        # {} ou absent arrive ici en None : la colonne est NOT NULL
        return self.cleaned_data.get("contexte") or {}

    def clean(self):
        cleaned = super().clean()
        type_ = cleaned.get("type")
        note = cleaned.get("note")
        email = (cleaned.get("email") or "").strip()
        consentement = cleaned.get("consentement_email")

        # Un feedback doit porter une note (0-5) ; un intérêt région n'en a pas.
        if type_ == RetourUtilisateur.Type.FEEDBACK and note is None:
            self.add_error("note", "Une note (0 à 5) est requise pour un feedback.")

        # RGPD : pas d'email sans consentement explicite. Si l'email est fourni
        # mais la case non cochée, on IGNORE l'email plutôt que d'échouer (le
        # reste du retour, note/commentaire, reste utile et anonyme).
        if email and not consentement:
            cleaned["email"] = ""
            cleaned["consentement_email"] = False

        # Avis avec email : rien qui rattache l'avis a la simulation (#645).
        if type_ == RetourUtilisateur.Type.FEEDBACK and cleaned.get("email"):
            cleaned["contexte"] = epurer_contexte_feedback(cleaned.get("contexte"))

        # Un intérêt région sans email n'a aucune valeur : on l'exige.
        if type_ == RetourUtilisateur.Type.INTERET_REGION and not cleaned.get("email"):
            self.add_error(
                "email",
                "Un email (avec consentement) est requis pour être tenu au "
                "courant de l'ouverture d'une région.",
            )

        return cleaned
