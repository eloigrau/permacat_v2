from django import forms
#from django.utils.text import slugify
import itertools
from local_summernote.widgets import SummernoteWidget
from bourseLibre.models import Asso, Adresse
from blog.models import Projet, Profil
from .models import Choix, ParticipantReunion, Reunion, Distance_ParticipantReunion, NoteDeFrais, get_typereunion
from bourseLibre.utils import slugify_pcat
from adherents.models import Adherent
from compta.models import Account
#from datetime import datetime

class DateInput(forms.DateInput):
    input_type = 'date'

class ReunionForm(forms.ModelForm):

    class Meta:
        model = Reunion
        fields = ['categorie', 'projet', 'titre', 'description', 'start_time']
        widgets = {
            'contenu': SummernoteWidget(),
              'start_time':  forms.DateInput(format=('%Y-%m-%d'),
                                          attrs={'class': 'form-control',
                                               'type': 'date'
                                            }),
        }

    def __init__(self, asso_slug, *args, **kwargs):
        super(ReunionForm, self).__init__(*args, **kwargs)
        self.fields['categorie'].choices = get_typereunion(asso_slug)

        #self.fields["projet"].choices = [('', "(Choisir d'abord un Dossier ci-dessus)"), ] #+ list(Choix.get_type_annonce_asso(""))

        self.fields['projet'].queryset = Projet.objects.filter(asso__slug=asso_slug, estArchive=False).order_by("titre")

        #elif self.instance.pk:
        #    self.fields["projet"].choices = ("0", "Global")
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.all().order_by("code")

    def save(self, userProfile):
        instance = super(ReunionForm, self).save(commit=False)

        max_length = Reunion._meta.get_field('slug').max_length
        instance.slug = orig = slugify_pcat(instance.titre, max_length)

        for x in itertools.count(1):
            if not Reunion.objects.filter(slug=instance.slug).exists():
                break

            # Truncate the original slug dynamically. Minus 1 for the hyphen.
            instance.slug = "%s-%d" % (orig[:max_length - len(str(x)) - 1], x)

        instance.auteur = userProfile

        instance.save()

        return instance


class ReunionDupliquerForm(forms.ModelForm):

    class Meta:
        model = Reunion
        fields = ['categorie', 'projet', 'titre', 'description', 'start_time']
        widgets = {
            'contenu': SummernoteWidget(),
             'start_time':  forms.DateInput(format=('%Y-%m-%d'),
                                          attrs={'class': 'form-control',
                                               'type': 'date'
                                            }),
        }

    def __init__(self, reunion, *args, **kwargs):
        super(ReunionDupliquerForm, self).__init__(*args, **kwargs)
        self.fields['categorie'].choices = [x for x in Choix.type_reunion if x[1] in Choix.type_reunion_asso[reunion.asso.slug]]
        self.fields['categorie'].initial = reunion.categorie
        self.fields['projet'].initial = reunion.projet
        self.fields['titre'].initial = reunion.titre
        self.fields['description'].initial = reunion.description
        self.fields['start_time'].initial = reunion.start_time
        self.fields['start_time'].initial = reunion.start_time

    def save(self, userProfil, reunion):
        instance = super(ReunionDupliquerForm, self).save(commit=False)

        max_length = Reunion._meta.get_field('slug').max_length
        instance.slug = orig = slugify_pcat(instance.titre, max_length)

        for x in itertools.count(1):
            if not Reunion.objects.filter(slug=instance.slug).exists():
                break

            # Truncate the original slug dynamically. Minus 1 for the hyphen.
            instance.slug = "%s-%d" % (orig[:max_length - len(str(x)) - 1], x)

        instance.auteur = userProfil


        adresse = Adresse.objects.create(
            rue=reunion.adresse.rue,
            code_postal=reunion.adresse.code_postal,
            commune=reunion.adresse.commune,
            telephone=reunion.adresse.telephone,
            latitude=reunion.adresse.latitude,
            longitude=reunion.adresse.longitude,
        )
        instance.adresse = adresse
        instance.asso = reunion.asso
        instance.save()

        return instance

class ReunionChangeForm(forms.ModelForm):

    class Meta:
        model = Reunion
        fields = ['asso', 'categorie', 'projet', 'titre', 'description', 'start_time', 'estArchive']
        widgets = {
            'contenu': SummernoteWidget(),
            'start_time': forms.DateInput(format=('%Y-%m-%d'),
                                          attrs={'class': 'form-control',
                                               'type': 'date'
                                            }),
        }

    def __init__(self, *args, **kwargs):
        # On extrait le paramètre personnalisé 'association' s'il est fourni
        asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)

        if asso_slug:
            # Filtrage du QuerySet du champ produit
            self.fields['projet'].queryset = Projet.objects.filter(asso__slug=asso_slug, estArchive=False).order_by(
                "titre")


class ParticipantReunionMultipleChoiceForm(forms.Form):
    participants = forms.ModelMultipleChoiceField(queryset=ParticipantReunion.objects.all(), required=True,
                                  label="",
        widget=forms.CheckboxSelectMultiple,)

    def __init__(self, asso_slug, *args, **kwargs):
        super(ParticipantReunionMultipleChoiceForm, self).__init__(*args, **kwargs)
        self.fields['participants'].choices = [(x.id, x.nom) for x in ParticipantReunion.objects.filter(asso__slug=asso_slug).order_by('nom')]

class ParticipantReunionChoiceForm(forms.Form):
    participant = forms.ModelChoiceField(queryset=ParticipantReunion.objects.all().order_by('nom'), required=True,
                                  label="Participant ", )

    def __init__(self, asso_slug, *args, **kwargs):
        super(ParticipantReunionChoiceForm, self).__init__(*args, **kwargs)
        self.fields['participant'].choices = [(x.id, x.nom) for x in ParticipantReunion.objects.filter(asso__slug=asso_slug).order_by('nom')]

class PrixMaxForm(forms.Form):
    prixMax = forms.CharField(required=True, label="Defraiement maximum (euros)",initial="2000" )
    tarifKilometrique = forms.CharField(required=True, label="Tarif kilometrique maximum", initial="0.6")


class ParticipantReunionForm(forms.ModelForm):
    class Meta:
        model = ParticipantReunion
        fields = ['nom']

    def save(self, adresse, asso):
        instance = super(ParticipantReunionForm, self).save(commit=False)
        instance.adresse = adresse
        instance.asso = asso
        instance.save()
        return instance

    def __init__(self, request, nom=None, *args, **kwargs):
        super(ParticipantReunionForm, self).__init__(request, *args, **kwargs)
        if nom:
            self.fields["nom"].initial = nom

class AdresseReunionForm(forms.ModelForm):
    class Meta:
        model = Reunion
        fields = ['adresse', ]

    def save(self, reunion, adresse):
        instance = super(ParticipantReunionForm, self).save(commit=False)
        instance.adresse = adresse
        instance.save()
        return instance


class Distance_ParticipantReunionForm(forms.ModelForm):

    class Meta:
        model = Distance_ParticipantReunion
        fields = ['type_trajet', 'distance', 'contexte_distance',]


class ChoixAdherent(forms.Form):
    adherent = forms.ModelChoiceField(queryset=Adherent.objects.all().order_by('nom'), required=True, label="Choisir un Adhérent", )

    class Meta:
        fields = ['adherent']

    def __init__(self, asso_slug, *args, **kwargs):
        super(ChoixAdherent, self).__init__(*args, **kwargs)
        self.fields['adherent'].choices = [("", "---------"), ] + [(x.id, x.nom) for x in Adherent.objects.filter(asso__slug=asso_slug).order_by('nom')]


class ChoixMembreGroupe(forms.Form):
    adherent = forms.ModelChoiceField(queryset=Profil.objects.all(), required=True, label="Choisir un Membre du groupe", )

    class Meta:
        fields = ['adherent']

    def __init__(self, asso_slug, *args, **kwargs):
        super(ChoixMembreGroupe, self).__init__(*args, **kwargs)
        self.fields['adherent'].choices = [("", "---------"), ] + [(x.id, x.username + "(" + x.first_name +" "+ x.last_name +")") for x in Asso.objects.get(slug=asso_slug).getProfils()]



class NoteDeFrais_form(forms.ModelForm):
    participant = forms.ModelChoiceField(queryset=ParticipantReunion.objects.all().order_by('nom'), required=False,
                                  label="Participant ", )

    def __init__(self, asso_slug, *args, **kwargs):
        super(NoteDeFrais_form, self).__init__(*args, **kwargs)
        self.fields['participant'].choices = [("", "---------"), ] + [(x.id, x.nom) for x in ParticipantReunion.objects.filter(asso__slug=asso_slug).order_by('nom')]

        # Rendre le projet de destination optionnel au niveau HTML (la validation se fait côté modèle)
        if asso_slug:
            self.fields['projet'].choices = [(p.id, p.titre + " (Cercle " + str(p.cercle) + ")") for p in
                                             Projet.objects.filter(asso__slug=asso_slug, estArchive=False).order_by("titre")]

        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.all().order_by("code")

    class Meta:
        model = NoteDeFrais
        fields = ['titre', 'participant', 'date_note', 'montant', 'projet', 'categorie', 'moyen', 'account', 'detail' ]


        widgets = {
              'date_note':  forms.DateInput(format=('%Y-%m-%d'),
                                          attrs={'class': 'form-control',
                                               'type': 'date'
                                            }),
            'detail': SummernoteWidget(),
            'projet': forms.Select(attrs={'class': 'form-select'}),
            'montant': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
        }

class NoteDeFrais_update_form(forms.ModelForm):
    participant = forms.ModelChoiceField(queryset=ParticipantReunion.objects.all().order_by('nom'), required=True,
                                  label="Payé par", )

    def __init__(self, asso_slug, *args, **kwargs):
        super(NoteDeFrais_update_form, self).__init__(*args, **kwargs)
        self.fields['participant'].choices = [("", "---------"), ] + [(x.id, x.nom) for x in ParticipantReunion.objects.filter(asso__slug=asso_slug).order_by('nom')]
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.all().order_by("code")

    class Meta:
        model = NoteDeFrais
        fields = ['titre', 'participant', 'date_note', 'montant', 'categorie', 'moyen', 'account', 'detail', 'estArchive' ]

        widgets = {
            'date_note':  forms.DateInput(format=('%Y-%m-%d'),
                                          attrs={'class': 'form-control',
                                               'type': 'date'
                                            }),
            'detail': SummernoteWidget(),
        }