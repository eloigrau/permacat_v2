from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory

from blog.models import Cercle, Projet
import json
from defraiement.models import Reunion, NoteDeFrais
from .models import (
    Account,
    AssoInfo,
    BudgetCercle,
    BudgetProjet,
    Client,
    Facture,
    FactureItem,
    FactureRecue,
    Product,
    RecuFiscal,
    Transaction,
)


class BudgetProjetForm(forms.ModelForm):
    class Meta:
        model = BudgetProjet
        fields = ['projet', 'titre', 'description', 'coef_km', 'budget_global_asso', 'budget_global_projet']

    def __init__(self, asso_slug, projet, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['projet'].choices = [
            (p.id, f"{p.titre} (Cercle {p.cercle})")
            for p in Projet.objects.filter(asso__slug=asso_slug, estArchive=False).order_by("titre")
        ]
        if projet:
            self.fields['projet'].initial = projet

    def save(self, commit=True):
        instance = super().save(commit=False)
        if not instance.projet.cercle:
            instance.projet.cercle, _ = Cercle.objects.get_or_create(asso=instance.asso, titre='Global')

        instance.budget_cercle, _ = BudgetCercle.objects.get_or_create(cercle=instance.projet.cercle)
        if commit:
            instance.save()
        return instance


class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = [
            'budget',
            'type_transaction',
            'account',
            'budget_destination',
            'libelle',
            'montant',
            'date',
            'description',
        ]
        widgets = {
            'budget': forms.Select(attrs={'class': 'form-select'}),
            'type_transaction': forms.Select(attrs={'class': 'form-select'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
            'budget_destination': forms.Select(attrs={'class': 'form-select'}),
            'libelle': forms.TextInput(attrs={'class': 'form-control'}),
            'montant': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'date': forms.DateInput(
                format=('%Y-%m-%d'),
                attrs={'class': 'form-control', 'type': 'date'}
            ),
        }

    def __init__(self, budgetprojet=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['budget_destination'].required = False
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.all().order_by("code")
        if budgetprojet:
            self.fields['budget'].initial = budgetprojet


class TransationChangeForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = [
            'type_transaction',
            'account',
            'budget_destination',
            'libelle',
            'montant',
            'date',
            'description',
        ]
        widgets = {
            'type_transaction': forms.Select(attrs={'class': 'form-select'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
            'budget_destination': forms.Select(attrs={'class': 'form-select'}),
            'libelle': forms.TextInput(attrs={'class': 'form-control'}),
            'montant': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'date': forms.DateInput(
                format=('%Y-%m-%d'),
                attrs={'class': 'form-control', 'type': 'date'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['budget_destination'].required = False
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.all().order_by("code")


class AssoInfoForm(forms.ModelForm):
    class Meta:
        model = AssoInfo
        fields = ['name', 'siret', 'adresse', 'iban', 'bic', 'is_default']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Mon Entreprise SAS'}),
            'siret': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '14 chiffres'}),
            'iban': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'FR76 ...'}),
            'bic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'XXXXXXXXXXX'}),
            'adresse': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ''}),
            'is_default': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ['name', 'description', 'unit_price', 'account']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nom du produit ou service'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Description optionnelle'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0.00'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.filter(code__startswith="7").order_by("code")

    def save(self, asso=None, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save(asso=asso)
        return instance


class FactureForm(forms.ModelForm):
    class Meta:
        model = Facture
        fields = ['client', 'projet', 'date_echeance']
        widgets = {
            'client': forms.Select(attrs={'class': 'form-select'}),
            'projet': forms.Select(attrs={'class': 'form-select'}),
            'date_echeance': forms.DateInput(
                format=('%Y-%m-%d'),
                attrs={'class': 'form-control', 'type': 'date'}
            ),
        }

    def __init__(self, *args, **kwargs):
        asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)
        if asso_slug:
            self.fields['projet'].queryset = Projet.objects.filter(asso__slug=asso_slug, estArchive=False).order_by("titre")

    def save(self, asso_info=None, doc_type=None, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save(asso_info=asso_info, doc_type=doc_type)
        return instance


class FactureChangeForm(FactureForm):
    pass


class FactureStatutForm(forms.ModelForm):
    class Meta:
        model = Facture
        fields = ['status']


class LigneFactureForm(forms.ModelForm):
    class Meta:
        model = FactureItem
        fields = ['product', 'quantity', 'account']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'account': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)
        if asso_slug:
            self.fields['product'].queryset = Product.objects.filter(asso__slug=asso_slug).order_by("-code_product")
        qs = Account.objects.filter(is_active=True, code__startswith="7").order_by("code")
        if self.instance and self.instance.pk and self.instance.account_id:
            qs = (qs | Account.objects.filter(pk=self.instance.account_id)).distinct().order_by("code")

        self.fields['account'].required = False
        self.fields['account'].queryset = qs


class BaseLigneFactureFormSet(forms.BaseInlineFormSet):
    def __init__(self, *args, **kwargs):
        self.asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)

    def _construct_form(self, i, **kwargs):
        kwargs['asso_slug'] = self.asso_slug
        return super()._construct_form(i, **kwargs)


FactureItemFormSet = inlineformset_factory(
    Facture,
    FactureItem,
    form=LigneFactureForm,
    formset=BaseLigneFactureFormSet,
    extra=1,
    can_delete=True,
    can_order=True,
)


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ['name', 'address', 'siret', 'telephone', 'email', 'infos']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nom ou Raison Sociale'}),
            'telephone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Téléphone'}),
            'email': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Email'}),
            'infos': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Infos complémentaires'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Adresse complète'}),
            'siret': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '14 chiffres (optionnel)'}),
        }

    def save(self, asso=None, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save(asso=asso)
        return instance


class RecuFiscalForm(forms.ModelForm):
    class Meta:
        model = RecuFiscal
        fields = [
            'asso_info',
            'nom_donateur',
            'prenom_donateur',
            'adresse_donateur',
            'montant',
            'date',
            'type_versement',
            'account',
            'description',
        ]
        widgets = {
            'date': forms.DateInput(
                format=('%Y-%m-%d'),
                attrs={'class': 'form-control', 'type': 'date'}
            ),
            'asso_info': forms.Select(attrs={'class': 'form-control'}),
            'nom_donateur': forms.TextInput(attrs={'class': 'form-control'}),
            'prenom_donateur': forms.TextInput(attrs={'class': 'form-control'}),
            'adresse_donateur': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'montant': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'type_versement': forms.Select(attrs={'class': 'form-control'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Infos complémentaires (option)'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account'].required = False
        self.fields['account'].queryset = Account.objects.filter(code__in=["74", "75", "708", "87"]).order_by("code")

    def save(self, asso=None, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save(asso=asso)
        return instance


def get_charge_accounts_queryset():
    """Retourne les comptes actifs de charges (classe 6 du PCG)."""
    return Account.objects.filter(
        is_active=True,
        direction=Account.Direction.DEPENSE,
        code__startswith="6",
    ).order_by("code")

class FactureRecueForm(forms.ModelForm):
    class Meta:
        model = FactureRecue
        fields = [
            'titre',
            'account',
            'doc',
            'date_echeance',
            'montant',
            'projet',
            'identifiant',
            'statut',
        ]
        widgets = {
            'titre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nom du produit ou service'}),
            'account': forms.Select(attrs={'class': 'form-select'}),
            'identifiant': forms.TextInput(attrs={'class': 'form-control'}),
            'montant': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'projet': forms.Select(attrs={'class': 'form-select'}),
            'statut': forms.Select(attrs={'class': 'form-select'}),
            'date_echeance': forms.DateInput(
                format=('%Y-%m-%d'),
                attrs={'class': 'form-control', 'type': 'date'}
            ),
        }

    def __init__(self, *args, **kwargs):
        self.asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)
        if self.asso_slug:
            self.fields['projet'].choices = [
                (p.id, f"{p.titre} (Cercle {p.cercle})")
                for p in Projet.objects.filter(asso__slug=self.asso_slug, estArchive=False).order_by("titre")
            ]
        charge_qs = get_charge_accounts_queryset()
        self.fields['account'].required = False
        self.fields['account'].queryset = charge_qs
        self.fields['account'].label_from_instance = lambda acc: f"{acc.display_label} ({acc.code})"

        # Pré-sélectionne le compte 60 à la création si disponible
        if not self.instance.pk and not self.initial.get('account'):
            compte_60 = charge_qs.filter(code="60").first()
            if compte_60:
                self.fields['account'].initial = compte_60.pk

        if self.asso_slug:
            self.fields['projet'].choices = [
                (p.id, f"{p.titre} (Cercle {p.cercle})")
                for p in Projet.objects.filter(asso__slug=self.asso_slug, estArchive=False).order_by("titre")
            ]

    def save(self, asso=None, commit=True):
        instance = super().save(commit=False)
        if asso is not None:
            instance.asso = asso
        if commit:
            instance.save()
        return instance


class FactureRecueChangeForm(FactureRecueForm):
    class Meta(FactureRecueForm.Meta):
        fields = [
            'titre',
            'account',
            'date_echeance',
            'montant',
            'projet',
            'identifiant',
            'statut',
        ]

    def __init__(self, *args, **kwargs):
        self.asso_slug = kwargs.pop('asso_slug', None)
        super().__init__(*args, **kwargs)
        charge_qs = get_charge_accounts_queryset()
        self.fields['account'].required = False
        self.fields['account'].queryset = charge_qs
        self.fields['account'].label_from_instance = lambda acc: f"{acc.display_label} ({acc.code})"

        # Pré-sélectionne le compte 60 à la création si disponible
        if not self.instance.pk and not self.initial.get('account'):
            compte_60 = charge_qs.filter(code="60").first()
            if compte_60:
                self.fields['account'].initial = compte_60.pk


