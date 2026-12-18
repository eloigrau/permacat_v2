from collections import defaultdict
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from blog.models import Cercle, Projet
from bourseLibre.models import Asso
from bourseLibre.utils import slugify_pcat_mini


def get_upload_path(instance, filename):
    splitted = filename.split('.')
    if len(splitted) == 2:
        name, ext = splitted[0], splitted[1]
    elif len(splitted) > 2:
        name, ext = splitted[:-1], splitted[-1]
    else:
        name, ext = splitted, "pdf"
    return 'documents/{asso}/{annee}/compta/{name}.{ext}'.format(
        asso=instance.asso.slug, annee=instance.annee.year, name=name, ext=ext
    )


def facture_get_upload_path(instance, filename):
    splitted = filename.split('.')
    if len(splitted) == 2:
        name, ext = splitted[0], splitted[1]
    elif len(splitted) > 2:
        name, ext = splitted[:-1], splitted[-1]
    else:
        name, ext = splitted, "pdf"
    return 'documents/{asso}/{annee}/compta/factures_emises/{name}.{ext}'.format(
        asso=instance.asso.slug, annee=instance.annee.year, name=name, ext=ext
    )


def facturerecue_get_upload_path(instance, filename):
    splitted = filename.split('.')
    if len(splitted) == 2:
        name, ext = splitted[0], splitted[1]
    elif len(splitted) > 2:
        name, ext = splitted[:-1], splitted[-1]
    else:
        name, ext = splitted, "jpg"
    return 'documents/{asso}/{annee}/compta/factures_recues/{name}.{ext}'.format(
        asso=instance.asso.slug, annee=instance.date_echeance.year, name=name, ext=ext
    )


class Account(models.Model):
    """Compte du plan comptable unifié (code PCG + libellé vulgarisé pour la saisie)."""
    class Direction(models.TextChoices):
        DEPENSE = "DEPENSE", "Dépense / Charge"
        RECETTE = "RECETTE", "Recette / Produit"
        AUTRE = "AUTRE", "Autre / Mixte"

    code = models.CharField(max_length=10, unique=True, verbose_name="Code PCG")
    label = models.CharField(max_length=120, verbose_name="Libellé officiel PCG")
    simple_label = models.CharField(
        max_length=120,
        blank=True,
        verbose_name="Libellé simplifié (saisie)",
        help_text="Nom clair affiché aux utilisateurs dans les formulaires.",
    )
    help_text = models.CharField(max_length=255, blank=True, verbose_name="Aide à la saisie")
    direction = models.CharField(
        max_length=10,
        choices=Direction.choices,
        default=Direction.DEPENSE,
        verbose_name="Sens comptable",
    )
    is_active = models.BooleanField(default=True, verbose_name="Proposé à la saisie")

    class Meta:
        ordering = ["code"]
        verbose_name = "Compte comptable"
        verbose_name_plural = "Comptes comptables"

    @property
    def display_label(self):
        return self.simple_label or self.label

    def __str__(self):
        return f"{self.code} - {self.display_label}"

class ComptabilisableMixin(models.Model):
    """Ajoute un type de transaction simplifié et un compte PCG par défaut."""
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        verbose_name="Compte comptable",
        blank=True,
        null=True,
    )

    class Meta:
        abstract = True


class BudgetCercle(models.Model):
    titre = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    cercle = models.ForeignKey(Cercle, on_delete=models.CASCADE, null=True, related_name='budget_cercle')
    slug = models.SlugField(max_length=100)

    def __str__(self):
        return self.titre

    @property
    def get_absolute_url(self):
        return reverse('compta:tableau_de_bord')

    def total_recettes(self, annee=None):
        return sum(projet.total_recettes(annee) for projet in self.budgetprojets.all())

    def total_depenses(self, annee=None):
        return sum(projet.total_depenses(annee) for projet in self.budgetprojets.all())

    def total_transfert(self, annee=None):
        return sum(projet.total_transfert(annee) for projet in self.budgetprojets.all())

    def total_defraiement(self, annee=None):
        return sum(projet.get_total_defraiements(annee) for projet in self.budgetprojets.filter(budget_global_projet=True))

    def solde(self, annee=None):
        return self.total_recettes(annee) - self.total_depenses(annee)

    def get_defraiements(self, annee=None):
        if not hasattr(self, 'defraiements'):
            self.defraiements = [budget.get_defraiements(annee) for budget in self.budgetprojets.filter(budget_global_projet=True)]
        return self.defraiements

    def get_ndf(self, annee=None):
        if not hasattr(self, 'ndf'):
            self.ndf = [budget.get_ndf(annee) for budget in self.budgetprojets.filter(budget_global_projet=True)]
        return self.ndf

    def get_bilan_global(self, annee=None):
        return BilanComptableGlobal(self, annee=annee).get_bilan_global()


class BudgetProjet(models.Model):
    budget_cercle = models.ForeignKey(BudgetCercle, on_delete=models.CASCADE, related_name='budgetprojets')
    projet = models.ForeignKey(Projet, on_delete=models.CASCADE, related_name='projet_budget', null=False)
    titre = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    actif = models.BooleanField(default=True)
    slug = models.SlugField(max_length=100)
    coef_km = models.DecimalField(verbose_name="Coefficient du defraiement km", max_digits=5, decimal_places=3, default=0.6)

    budget_global_projet = models.BooleanField(
        verbose_name="Budget global du projet (celui qui paye les defraiements et notes de frais)",
        default=False,
    )
    budget_global_asso = models.BooleanField(
        verbose_name="Budget global du Groupe (celui qui prend en charge les frais généraux)",
        default=False,
    )

    def __str__(self):
        return f"{self.titre} (Projet : {self.projet.titre})" if self.budget_global_projet else f"{self.titre}* (Projet : {self.projet.titre})"

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude=exclude)
        if self.projet and self.budget_global_asso:
            b = BudgetProjet.objects.exclude(projet=self.projet).filter(projet__asso=self.projet.asso, budget_global_asso=True)
            if b.exists():
                raise ValidationError("Il ne peut y avoir qu'un seul budget global pour le collectif " + str(self.projet) + " ( " + str(b) + " )")

        if self.projet and self.budget_global_projet:
            b = BudgetProjet.objects.filter(projet=self.projet, budget_global_projet=True)
            if b.exists():
                raise ValidationError("Il ne peut y avoir qu'un seul budget global pour le projet " + str(self.projet) + " ( " + str(b) + " )")

    @property
    def asso(self):
        return self.projet.asso

    @property
    def get_titre(self):
        return self.titre

    def get_absolute_url(self):
        return reverse('compta:detail_budget', kwargs={'budget_id': self.id})

    def get_factures_recues(self, annee=None):
        if not hasattr(self, 'facturesrecues'):
            if self.budget_global_projet:
                if annee:
                    self.facturesrecues = self.projet.facture_recue.exclude(statut='ANNULEE').filter(date_echeance__year=annee)
                else:
                    self.facturesrecues = self.projet.facture_recue.exclude(statut='ANNULEE')
            else:
                self.facturesrecues = self.projet.facture_recue.none()
            self.facturesrecues_total = self.facturesrecues.aggregate(total=Sum('montant'))["total"] or 0.0
        return self.facturesrecues

    def get_total_factures_recues(self, annee=None):
        if not hasattr(self, 'facturesrecues_total'):
            self.get_factures_recues(annee)
        return self.facturesrecues_total

    def get_total_factures_recues_nonpayees(self, annee=None):
        qs = self.get_factures_recues(annee).filter(statut='RECUE')
        if annee:
            qs = qs.filter(date_echeance__year=annee)
        return qs.aggregate(total=Sum('montant'))["total"] or 0.0

    def get_factures_emises(self, annee=None):
        if not hasattr(self, 'facturesemises'):
            if not self.projet or not self.budget_global_projet:
                self.facturesemises = Facture.objects.none()
            else:
                if annee:
                    self.facturesemises = self.projet.facture_emise.filter(date_echeance__year=annee).exclude(Q(status='REJECTED') | Q(status='DRAFT'))
                else:
                    self.facturesemises = self.projet.facture_emise.exclude(Q(status='REJECTED') | Q(status='DRAFT'))
        return self.facturesemises

    def get_total_factures_emises(self, annee=None):
        if not hasattr(self, 'facturesemises_total'):
            self.facturesemises_total = sum([float(t.total_ttc) for t in self.get_factures_emises(annee)])
        return self.facturesemises_total

    def get_total_factures_emises_nonpayees(self, annee=None):
        return sum([t.total_ttc for t in self.get_factures_emises(annee).exclude(status='PAID')])

    def get_frais_km(self, annee=None):
        if self.budget_global_projet:
            if annee:
                return self.projet.defraiement_km.filter(start_time__year=annee)
            return self.projet.defraiement_km.all()
        return self.projet.defraiement_km.none()

    def total_recettes(self, annee=None):
        if annee:
            recettes_pures = self.transactions.filter(type_transaction='RECETTE', date__year=annee).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_recus = Transaction.objects.filter(type_transaction='TRANSFERT', date__year=annee, budget_destination=self).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
        else:
            recettes_pures = self.transactions.filter(type_transaction='RECETTE').aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_recus = Transaction.objects.filter(type_transaction='TRANSFERT', budget_destination=self).aggregate(
                total=models.Sum('montant'))['total'] or 0.0

        factures_emises_total = self.get_total_factures_emises(annee)
        return float(recettes_pures) + float(transferts_recus) + factures_emises_total

    def total_recettes_nonpayees(self, annee=None):
        return self.get_total_factures_emises_nonpayees(annee)

    def total_transfert(self, annee=None):
        if annee:
            transferts_emis = self.transactions.filter(type_transaction='TRANSFERT', date__year=annee).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_recus = Transaction.objects.filter(type_transaction='TRANSFERT', date__year=annee, budget_destination=self).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
        else:
            transferts_emis = self.transactions.filter(type_transaction='TRANSFERT').aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_recus = Transaction.objects.filter(type_transaction='TRANSFERT', budget_destination=self).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
        return float(transferts_recus) - float(transferts_emis)

    def total_depenses(self, annee=None):
        if annee:
            depenses_pures = self.transactions.filter(type_transaction='DEPENSE', date__year=annee).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_emis = self.transactions.filter(type_transaction='TRANSFERT', date__year=annee).aggregate(
                total=models.Sum('montant'))['total'] or 0.0
        else:
            depenses_pures = self.transactions.filter(type_transaction='DEPENSE').aggregate(
                total=models.Sum('montant'))['total'] or 0.0
            transferts_emis = self.transactions.filter(type_transaction='TRANSFERT').aggregate(
                total=models.Sum('montant'))['total'] or 0.0
        factures_recues = self.get_total_factures_recues(annee)
        defraiements = self.get_total_defraiements(annee)
        ndf = self.get_total_ndf(annee)
        return float(depenses_pures) + float(transferts_emis) + float(factures_recues) + float(defraiements) + ndf

    def total_depenses_nonpayees(self, annee=None):
        return self.get_total_factures_recues_nonpayees(annee)

    def solde(self, annee=None):
        return self.total_recettes(annee) - self.total_depenses(annee)

    def get_defraiements(self, annee=None):
        if not hasattr(self, 'defraiements'):
            if self.budget_global_projet:
                if annee:
                    self.defraiements = self.projet.defraiement_km.filter(start_time__year=annee)
                else:
                    self.defraiements = self.projet.defraiement_km.all()
            else:
                self.defraiements = self.projet.defraiement_km.none()
        return self.defraiements

    def get_total_defraiements(self, annee=None):
        if not hasattr(self, 'defraiements_total'):
            self.defraiements_total = sum([t.get_total_frais_km(taux=float(self.coef_km)) for t in self.get_defraiements(annee)])
        return self.defraiements_total

    def get_ndf(self, annee=None):
        if not hasattr(self, 'ndf'):
            if self.budget_global_projet:
                if annee:
                    self.ndf = self.projet.ndf.filter(date_note__year=annee)
                else:
                    self.ndf = self.projet.ndf.all()
            else:
                self.ndf = self.projet.ndf.none()
        return self.ndf

    def get_total_ndf(self, annee=None):
        if not hasattr(self, 'ndf_total'):
            self.ndf_total = sum([float(t.montant) for t in self.get_ndf(annee) if t.montant])
        return self.ndf_total


class Transaction(models.Model):
    TYPE_CHOICES = [
        ('RECETTE', 'Recette'),
        ('DEPENSE', 'Dépense'),
        ('TRANSFERT', 'Transfert sortant (vers un autre projet)'),
    ]

    budget = models.ForeignKey(BudgetProjet, on_delete=models.CASCADE, related_name='transactions')

    budget_destination = models.ForeignKey(
        BudgetProjet,
        on_delete=models.SET_NULL,
        related_name='transferts_recus',
        blank=True,
        null=True,
        help_text="Sélectionner uniquement s'il s'agit d'un transfert"
    )

    type_transaction = models.CharField(max_length=10, choices=TYPE_CHOICES)
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="transactions",
        verbose_name="Catégorie / Compte comptable",
        limit_choices_to={"is_active": True},
        blank=True,
        null=True,
    )
    libelle = models.CharField(max_length=200, verbose_name="Libellé")
    montant = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0.01)])
    date = models.DateField()
    description = models.TextField(blank=True, null=True)

    def clean(self):
        super().clean()

        if self.type_transaction == 'TRANSFERT':
            if not self.budget_destination:
                raise ValidationError({'budget_destination': "Un projet de destination est obligatoire pour un transfert."})
            if self.budget == self.budget_destination:
                raise ValidationError({'budget_destination': "Le projet de destination doit être différent du projet d'origine."})
            self.account = None
        else:
            if self.budget_destination:
                self.budget_destination = None
            if self.account and self.account.direction in ('RECETTE', 'DEPENSE') and self.account.direction != self.type_transaction:
                raise ValidationError({
                    'account': "Ce compte comptable ne correspond pas au sens (Recette / Dépense) sélectionné."
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        compte_str = f" [{self.account.code}]" if self.account else ""
        if self.type_transaction == 'TRANSFERT':
            return f"TRANSFERT: {self.budget.titre} → {self.budget_destination.titre} ({self.montant}€)"
        return f"{self.type_transaction}{compte_str} - {self.libelle} ({self.montant}€)"

    def get_absolute_url(self):
        return self.budget.get_absolute_url()

    def get_update_url(self):
        return reverse('compta:modifier_transaction', kwargs={'pk': self.pk})

    def get_delete_url(self):
        return reverse('compta:supprimer_transaction', kwargs={'pk': self.pk})


class DocumentType(models.TextChoices):
    DEVIS = 'DEVIS', 'Devis'
    FACTURE = 'FACTURE', 'Facture'


class DocumentStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Brouillon'
    SENT = 'SENT', 'Envoyé'
    ACCEPTED = 'ACCEPTED', 'Accepté'
    REJECTED = 'REJECTED', 'Refusé'
    PAID = 'PAID', 'Payé'


class Client(models.Model):
    code_client = models.CharField(max_length=20, unique=True, verbose_name="Code Client", blank=True)
    name = models.CharField(max_length=255, verbose_name="Nom ou Raison sociale")
    address = models.TextField(verbose_name="Adresse")
    siret = models.CharField(max_length=20, blank=True, null=True, verbose_name="SIRET")
    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)
    email = models.CharField(max_length=100, blank=True, null=True, verbose_name="Email")
    telephone = models.CharField(max_length=15, blank=True, null=True, verbose_name="Telephone")
    infos = models.TextField(blank=True, null=True, verbose_name="Infos complémentaires")

    class Meta:
        verbose_name = "Client"
        verbose_name_plural = "Clients"

    def __str__(self):
        return f"[{self.code_client}] {self.name}"

    @property
    def get_absolute_url(self):
        return reverse('compta:client_update', kwargs={'pk': self.pk})

    def save(self, asso=None, *args, **kwargs):
        if not self.code_client:
            if asso:
                self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"CLI-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            with transaction.atomic():
                derniere = Client.objects.select_for_update().filter(
                    asso=self.asso,
                    code_client__startswith=prefixe
                ).order_by('id').last()

                if derniere:
                    dernier_numero = int(derniere.code_client.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                self.code_client = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)


class Product(models.Model):
    code_product = models.CharField(max_length=20, unique=True, verbose_name="Code Produit", blank=True)
    name = models.CharField(max_length=255, verbose_name="Nom du produit")
    description = models.TextField(blank=True, verbose_name="Description")
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        verbose_name="Prix unitaire HT (€)"
    )
    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "Produit"
        verbose_name_plural = "Produits"

    def __str__(self):
        return f"[{self.code_product}] {self.name} - {self.unit_price} €"

    def get_absolute_url(self):
        return reverse('compta:product_update', kwargs={'pk': self.pk})

    def save(self, asso=None, *args, **kwargs):
        if not self.code_product:
            if asso:
                self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"P-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            with transaction.atomic():
                derniere = Product.objects.select_for_update().filter(
                    asso=self.asso,
                    code_product__startswith=prefixe
                ).order_by('id').last()

                if derniere:
                    dernier_numero = int(derniere.code_product.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                self.code_product = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)


class AssoInfo(models.Model):
    name = models.CharField(max_length=255, verbose_name="Nom / Raison sociale")
    siret = models.CharField(max_length=20, verbose_name="SIRET")
    iban = models.CharField(max_length=38, verbose_name="IBAN")
    bic = models.CharField(max_length=11, verbose_name="BIC")
    is_default = models.BooleanField(default=False, verbose_name="Vendeur par défaut")
    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)
    adresse = models.TextField(max_length=255, null=True)

    class Meta:
        verbose_name = "Vendeur"
        verbose_name_plural = "Vendeurs"
        constraints = [
            models.UniqueConstraint(fields=['asso', 'is_default'], name='unique defaut par Groupe')
        ]

    def __str__(self):
        return f"{self.name} ({self.siret})"

    def get_absolute_url(self):
        return reverse('compta:asso_info_update', kwargs={'pk': self.pk})


class Facture(models.Model):
    number = models.CharField(max_length=50, unique=True, verbose_name="Numéro de facture")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="factures", verbose_name="Client")
    created_at = models.DateField(auto_now_add=True, verbose_name="Date d'émission")
    date_echeance = models.DateField(verbose_name="Date d'échéance")

    asso_info = models.ForeignKey(AssoInfo, on_delete=models.PROTECT, related_name="documents", verbose_name="AssoInfo", null=False)
    projet = models.ForeignKey(Projet, on_delete=models.CASCADE, related_name='facture_emise', blank=True, null=True)

    document_type = models.CharField(max_length=10, choices=DocumentType.choices, default=DocumentType.FACTURE)
    status = models.CharField(max_length=10, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)
    is_archived = models.BooleanField(default=False)
    facture_link = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = "Facture"
        verbose_name_plural = "Factures"

    def __str__(self):
        return f"Facture {self.number} - {self.client.name}"

    def get_absolute_url(self):
        return reverse('compta:document_detail', kwargs={'pk': self.pk})

    def get_update_url(self):
        return reverse('compta:document_update', kwargs={'pk': self.pk})

    @property
    def total_ht(self):
        return sum(item.total_ht for item in self.items.all())

    @property
    def total_ttc(self):
        return self.total_ht

    def save(self, asso_info=None, doc_type=None, *args, **kwargs):
        if not self.number and asso_info and doc_type:
            self.asso_info = asso_info
            self.document_type = doc_type
            pre_prefixe = "FA" if doc_type == DocumentType.FACTURE else "DEV"
            annee_en_cours = timezone.now().year
            prefixe = f"{pre_prefixe}-{slugify_pcat_mini(self.asso_info.asso.nom[:5])}-{annee_en_cours}-"

            with transaction.atomic():
                derniere = Facture.objects.select_for_update().filter(
                    asso_info=self.asso_info,
                    number__startswith=prefixe
                ).order_by('id').last()

                if derniere:
                    dernier_numero = int(derniere.number.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                self.number = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)


class FactureItem(models.Model):
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, verbose_name="Produit")
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="facture_items",
        verbose_name="Compte de produit",
        #limit_choices_to={"is_active": True, "direction": "RECETTE"},
        blank=True,
        null=True,
    )
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)], verbose_name="Quantité")
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Prix unitaire HT appliqué"
    )

    def save(self, *args, **kwargs):
        if not self.unit_price and self.product_id:
            self.unit_price = self.product.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Facture {self.facture.number} - {self.product.name} - {self.quantity} - {self.total_ht} euros"

    class Meta:
        verbose_name = "Ligne de facture"
        verbose_name_plural = "Lignes de facture"


    @property
    def total_ht(self):
        return float(self.unit_price) * float(self.quantity)


class RecuFiscal(models.Model):
    TYPE_CHOICES = [
        ('DON', 'Don'),
        ('COTISATION', 'Cotisation'),
    ]

    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)
    asso_info = models.ForeignKey(AssoInfo, on_delete=models.CASCADE)
    nom_donateur = models.CharField(max_length=100)
    prenom_donateur = models.CharField(max_length=100)
    adresse_donateur = models.TextField()
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    date = models.DateField()
    type_versement = models.CharField(max_length=10, choices=TYPE_CHOICES, default='DON')
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="recus_fiscaux",
        verbose_name="Compte comptable",
        limit_choices_to={"is_active": True, "direction": "RECETTE"},
        blank=True,
        null=True,
    )
    numero_recu = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True, verbose_name="Description")

    def __str__(self):
        return f"Reçu n°{self.numero_recu} - {self.nom_donateur}"

    def get_absolute_url(self):
        return reverse('compta:recu_detail', kwargs={'pk': self.pk})

    def save(self, asso=None, *args, **kwargs):
        if not self.numero_recu:
            self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"RF-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            with transaction.atomic():
                dernier_recu = RecuFiscal.objects.select_for_update().filter(
                    asso=self.asso,
                    numero_recu__startswith=prefixe
                ).order_by('id').last()

                if dernier_recu:
                    dernier_numero = int(dernier_recu.numero_recu.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                self.numero_recu = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)


class FactureRecueStatus(models.TextChoices):
    RECUE = 'RECUE', 'Reçue (non payée)'
    PAYEE = 'PAYEE', 'Payée'
    ANNULEE = 'ANNULEE', 'Annulée'


class FactureRecue(models.Model):
    titre = models.CharField(max_length=100)
    identifiant = models.CharField(max_length=50)
    date_echeance = models.DateField(verbose_name="Date d'échéance")
    projet = models.ForeignKey(Projet, on_delete=models.CASCADE, related_name='facture_recue', blank=True, null=True)
    statut = models.CharField(max_length=10, choices=FactureRecueStatus.choices, default=FactureRecueStatus.RECUE)
    is_archived = models.BooleanField(default=False)
    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)
    doc = models.FileField(verbose_name='Facture Reçue', upload_to=facturerecue_get_upload_path)
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="factures_recues",
        verbose_name="Catégorie / Compte de charge",
        limit_choices_to={"is_active": True, "direction": "DEPENSE"},
        blank=True,
        null=True,
    )

    class Meta:
        verbose_name = "Facture Reçue"
        verbose_name_plural = "Factures Reçues"

    def __str__(self):
        return f"Facture reçue {self.titre} - {self.identifiant}"

    def get_download_url(self):
        return reverse("compta:download_facturerecue", kwargs={"pk": self.pk})

    def get_update_url(self):
        return reverse('compta:facturerecue_update', kwargs={'pk': self.pk})

#
# class BilanComptableGlobal:
#     """Agrégateur comptable global par compte PCG unifié (Option 2) pour un BudgetCercle."""
#
#     def __init__(self, budget_cercle, annee=None, inclure_recus_fiscaux=False):
#         self.budget_cercle = budget_cercle
#         self.annee = annee
#         self.inclure_recus_fiscaux = inclure_recus_fiscaux
#
#         self.budgets_projets = list(
#             budget_cercle.budgetprojets.select_related("projet", "projet__asso").all()
#         )
#         self.budget_ids = [bp.id for bp in self.budgets_projets]
#         self.projet_ids = list({bp.projet_id for bp in self.budgets_projets if bp.projet_id})
#         self.budgets_globaux_par_projet = {
#             bp.projet_id: bp
#             for bp in self.budgets_projets
#             if bp.budget_global_projet and bp.projet_id
#         }
#
#     @staticmethod
#     def _to_decimal(val):
#         if val is None:
#             return Decimal("0.00")
#         return val if isinstance(val, Decimal) else Decimal(str(val))
#
#     def _filtre_annee(self, field_name):
#         if not self.annee:
#             return Q()
#         return Q(**{f"{field_name}__year": self.annee})
#
#     @staticmethod
#     def _determiner_nature(code):
#         if not code or not code[0].isdigit():
#             return "AUTRE"
#         if code.startswith("7"):
#             return "PRODUIT"
#         if code.startswith("6"):
#             return "CHARGE"
#         if code.startswith("87"):
#             return "CONTRIBUTION_PRODUIT"
#         if code.startswith("86"):
#             return "CONTRIBUTION_CHARGE"
#         return "AUTRE"
#
#     def _init_comptes_map(self):
#         comptes = {}
#         for acc in Account.objects.all().order_by("code"):
#             comptes[acc.code] = {
#                 "account_id": acc.id,
#                 "code": acc.code,
#                 "label": acc.label,
#                 "help_text": acc.help_text,
#                 "classe": acc.code[0] if acc.code and acc.code[0].isdigit() else "",
#                 "nature": self._determiner_nature(acc.code),
#                 "total_transactions": Decimal("0.00"),
#                 "total_factures_recues": Decimal("0.00"),
#                 "total_factures_emises": Decimal("0.00"),
#                 "total_ndf": Decimal("0.00"),
#                 "total_defraiements": Decimal("0.00"),
#                 "total_recus_fiscaux": Decimal("0.00"),
#                 "total_general": Decimal("0.00"),
#             }
#         return comptes
#
#     def _get_or_create_entry(self, comptes, code, label=None, simple_label=None, account_id=None):
#         key = code or "NON_VENTILE"
#         if key not in comptes:
#             default_label = "Non ventilé (sans compte PCG)" if key == "NON_VENTILE" else (label or "Compte inconnu")
#             comptes[key] = {
#                 "account_id": account_id,
#                 "code": key,
#                 "label": default_label,
#                 "simple_label": simple_label or default_label,
#                 "help_text": "",
#                 "classe": key[0] if key and key[0].isdigit() else "",
#                 "nature": self._determiner_nature(key),
#                 "total_transactions": Decimal("0.00"),
#                 "total_factures_recues": Decimal("0.00"),
#                 "total_factures_emises": Decimal("0.00"),
#                 "total_ndf": Decimal("0.00"),
#                 "total_defraiements": Decimal("0.00"),
#                 "total_recus_fiscaux": Decimal("0.00"),
#                 "total_general": Decimal("0.00"),
#             }
#         return comptes[key]
#
#     def agreger_par_compte(self):
#         """Consolide toutes les sources comptables du cercle par code de compte PCG."""
#         from defraiement.models import NoteDeFrais, Reunion
#
#         comptes = self._init_comptes_map()
#         account_fields = ("account_id", "account__code", "account__label", "account__simple_label")
#
#         # 1. Transactions directes (hors transferts inter-budgets)
#         tx_qs = (
#             Transaction.objects.filter(self._filtre_annee("date"), budget__projet__asso=self.budget_cercle.cercle.asso,  budget_id__in=self.budget_ids)
#             .exclude(type_transaction="TRANSFERT")
#             .values(*account_fields)
#             .annotate(total=Sum("montant"))
#         )
#         for row in tx_qs:
#             entry = self._get_or_create_entry(
#                 comptes,
#                 row["account__code"],
#                 row["account__label"],
#                 row["account__simple_label"],
#                 row["account_id"],
#             )
#             entry["total_transactions"] += self._to_decimal(row["total"])
#
#         # 2. Factures reçues (hors annulées)
#         fr_qs = (
#             FactureRecue.objects.filter(self._filtre_annee("date_echeance"), asso=self.budget_cercle.cercle.asso, projet_id__in=self.projet_ids)
#             .exclude(statut=FactureRecueStatus.ANNULEE)
#             .values(*account_fields)
#             .annotate(total=Sum("montant"))
#         )
#         for row in fr_qs:
#             entry = self._get_or_create_entry(
#                 comptes,
#                 row["account__code"],
#                 row["account__label"],
#                 row["account__simple_label"],
#                 row["account_id"],
#             )
#             entry["total_factures_recues"] += self._to_decimal(row["total"])
#
#         # 3. Lignes de factures émises (hors brouillons et refusées)
#         fi_qs = (
#             FactureItem.objects.filter(
#                 self._filtre_annee("facture__date_echeance"),
#                 facture__asso_info__asso=self.budget_cercle.cercle.asso,
#                 facture__projet_id__in=self.projet_ids,
#             )
#             .exclude(facture__status__in=[DocumentStatus.DRAFT, DocumentStatus.REJECTED])
#             .values(*account_fields)
#             .annotate(total=Sum(F("quantity") * F("unit_price")))
#         )
#         for row in fi_qs:
#             entry = self._get_or_create_entry(
#                 comptes,
#                 row["account__code"],
#                 row["account__label"],
#                 row["account__simple_label"],
#                 row["account_id"],
#             )
#             entry["total_factures_emises"] += self._to_decimal(row["total"])
#
#         # 4. Notes de frais (uniquement sur les projets ayant un budget_global_projet)
#         projets_globaux_ids = list(self.budgets_globaux_par_projet.keys())
#         if projets_globaux_ids:
#             ndf_qs = (
#                 NoteDeFrais.objects.filter(
#                     self._filtre_annee("date_note"),
#                     asso=self.budget_cercle.cercle.asso,
#                     projet_id__in=projets_globaux_ids,
#                 )
#                 .values(*account_fields)
#                 .annotate(total=Sum("montant"))
#             )
#             for row in ndf_qs:
#                 entry = self._get_or_create_entry(
#                     comptes,
#                     row["account__code"],
#                     row["account__label"],
#                     row["account__simple_label"],
#                     row["account_id"],
#                 )
#                 entry["total_ndf"] += self._to_decimal(row["total"])
#
#             # 5. Défraiements kilométriques (agrégés par projet et compte, multipliés par coef_km)
#             km_qs = (
#                 Reunion.objects.filter(
#                     self._filtre_annee("start_time"),
#                     asso=self.budget_cercle.cercle.asso,
#                     projet_id__in=projets_globaux_ids,
#                 )
#                 .values("projet_id", *account_fields)
#                 .annotate(total_km=Sum("distance_km"))
#             )
#             for row in km_qs:
#                 bp = self.budgets_globaux_par_projet.get(row["projet_id"])
#                 if not bp:
#                     continue
#                 montant_km = (
#                     self._to_decimal(row["total_km"]) * self._to_decimal(bp.coef_km)
#                 ).quantize(Decimal("0.01"))
#                 code = row["account__code"] or "625"
#                 entry = self._get_or_create_entry(
#                     comptes,
#                     code,
#                     row["account__label"] or "Déplacements, missions et réceptions",
#                     row["account__simple_label"],
#                     row["account_id"],
#                 )
#                 entry["total_defraiements"] += montant_km
#
#         # 6. Optionnel : Reçus fiscaux rattachés aux associations des projets du cercle
#         if self.inclure_recus_fiscaux:
#             asso_ids = list({
#                 bp.projet.asso_id
#                 for bp in self.budgets_projets
#                 if bp.projet_id and bp.projet.asso_id
#             })
#             if asso_ids:
#                 rf_qs = (
#                     RecuFiscal.objects.filter(
#                         self._filtre_annee("date"),
#                         asso_id__in=asso_ids,
#                     )
#                     .values(*account_fields)
#                     .annotate(total=Sum("montant"))
#                 )
#                 for row in rf_qs:
#                     entry = self._get_or_create_entry(
#                         comptes,
#                         row["account__code"],
#                         row["account__label"],
#                         row["account__simple_label"],
#                         row["account_id"],
#                     )
#                     entry["total_recus_fiscaux"] += self._to_decimal(row["total"])
#
#         # Calcul des totaux par ligne et tri par code PCG (NON_VENTILE en dernier)
#         resultat = {}
#         sorted_codes = sorted(comptes.keys(), key=lambda c: (c == "NON_VENTILE", c))
#         for code in sorted_codes:
#             entry = comptes[code]
#             entry["total_general"] = (
#                 entry["total_transactions"]
#                 + entry["total_factures_recues"]
#                 + entry["total_factures_emises"]
#                 + entry["total_ndf"]
#                 + entry["total_defraiements"]
#                 + entry["total_recus_fiscaux"]
#             )
#             if code != "NON_VENTILE" or entry["total_general"] != Decimal("0.00"):
#                 resultat[code] = entry
#
#         return resultat
#
#     def _calculer_transferts_cercle(self):
#         """Calcule les transferts sortants/entrants du cercle (solde net = 0 si tous internes au cercle)."""
#         filtres = self._filtre_annee("date")
#         emis = (
#             Transaction.objects.filter(filtres, budget__projet__asso=self.budget_cercle.cercle.asso, type_transaction="TRANSFERT", budget_id__in=self.budget_ids)
#             .aggregate(total=Sum("montant"))["total"]
#         )
#         recus = (
#             Transaction.objects.filter(filtres, budget__projet__asso=self.budget_cercle.cercle.asso, type_transaction="TRANSFERT", budget_destination_id__in=self.budget_ids)
#             .aggregate(total=Sum("montant"))["total"]
#         )
#         emis_dec = self._to_decimal(emis)
#         recus_dec = self._to_decimal(recus)
#         return {
#             "transferts_emis": emis_dec,
#             "transferts_recus": recus_dec,
#             "transferts_nets": recus_dec - emis_dec,
#         }
#
#     def get_bilan_global(self):
#         """Retourne le bilan consolidé complet du BudgetCercle."""
#         comptes = self.agreger_par_compte()
#         transferts = self._calculer_transferts_cercle()
#
#         total_produits = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "PRODUIT"),
#             Decimal("0.00"),
#         )
#         total_charges = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CHARGE"),
#             Decimal("0.00"),
#         )
#         total_contributions_86 = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_CHARGE"),
#             Decimal("0.00"),
#         )
#         total_contributions_87 = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_PRODUIT"),
#             Decimal("0.00"),
#         )
#         total_non_ventile = (
#             comptes["NON_VENTILE"]["total_general"] if "NON_VENTILE" in comptes else Decimal("0.00")
#         )
#
#         # Détail par budget de projet
#         detail_budgets = []
#         total_recettes_nonpayees = Decimal("0.00")
#         total_depenses_nonpayees = Decimal("0.00")
#
#         for bp in self.budgets_projets:
#             rec = self._to_decimal(bp.total_recettes(self.annee))
#             dep = self._to_decimal(bp.total_depenses(self.annee))
#             rec_np = self._to_decimal(bp.total_recettes_nonpayees(self.annee))
#             dep_np = self._to_decimal(bp.total_depenses_nonpayees(self.annee))
#
#             total_recettes_nonpayees += rec_np
#             total_depenses_nonpayees += dep_np
#
#             detail_budgets.append({
#                 "budget_projet": bp,
#                 "projet": bp.projet,
#                 "recettes": rec,
#                 "depenses": dep,
#                 "solde": rec - dep,
#                 "recettes_nonpayees": rec_np,
#                 "depenses_nonpayees": dep_np,
#             })
#
#         return {
#             "annee": self.annee,
#             "par_compte": comptes,
#             "totaux": {
#                 "total_recettes": total_produits,
#                 "total_depenses": total_charges,
#                 "resultat_net": total_produits - total_charges,
#                 "contributions_volontaires_86": total_contributions_86,
#                 "contributions_volontaires_87": total_contributions_87,
#                 "non_ventile": total_non_ventile,
#                 "recettes_nonpayees": total_recettes_nonpayees,
#                 "depenses_nonpayees": total_depenses_nonpayees,
#                 **transferts,
#             },
#             "par_budget_projet": detail_budgets,
#         }

#
# class BilanComptableGlobal:
#     """Agrégateur comptable global optimisé (requêtes SQL groupées) pour un BudgetCercle."""
#
#     ZERO = Decimal("0.00")
#
#     def __init__(self, budget_cercle, annee=None, inclure_recus_fiscaux=False):
#         self.budget_cercle = budget_cercle
#         self.annee = annee
#         self.inclure_recus_fiscaux = inclure_recus_fiscaux
#
#         self.budgets_projets = list(
#             budget_cercle.budgetprojets.select_related("projet", "projet__asso").all()
#         )
#         self.budget_ids = [bp.id for bp in self.budgets_projets]
#         self.projet_ids = list({bp.projet_id for bp in self.budgets_projets if bp.projet_id})
#         self.budgets_globaux_par_projet = {
#             bp.projet_id: bp
#             for bp in self.budgets_projets
#             if bp.budget_global_projet and bp.projet_id
#         }
#
#     @classmethod
#     def _d(cls, val):
#         if val is None:
#             return cls.ZERO
#         return val if isinstance(val, Decimal) else Decimal(str(val))
#
#     def _q_annee(self, field_name):
#         if not self.annee:
#             return Q()
#         return Q(**{f"{field_name}__year": self.annee})
#
#     @staticmethod
#     def _nature(code):
#         if not code or not code[0].isdigit():
#             return "AUTRE"
#         if code.startswith("7"):
#             return "PRODUIT"
#         if code.startswith("6"):
#             return "CHARGE"
#         if code.startswith("87"):
#             return "CONTRIBUTION_PRODUIT"
#         if code.startswith("86"):
#             return "CONTRIBUTION_CHARGE"
#         return "AUTRE"
#
#     def _init_comptes(self):
#         comptes = {}
#         qs = Account.objects.only(
#             "id", "code", "label", "simple_label", "help_text", "direction", "is_active"
#         ).order_by("code")
#         for acc in qs:
#             comptes[acc.code] = {
#                 "account_id": acc.id,
#                 "code": acc.code,
#                 "label": acc.label,
#                 "simple_label": acc.simple_label or acc.label,
#                 "help_text": acc.help_text,
#                 "classe": acc.code[0] if acc.code and acc.code[0].isdigit() else "",
#                 "nature": self._nature(acc.code),
#                 "total_transactions": self.ZERO,
#                 "total_factures_recues": self.ZERO,
#                 "total_factures_emises": self.ZERO,
#                 "total_ndf": self.ZERO,
#                 "total_defraiements": self.ZERO,
#                 "total_recus_fiscaux": self.ZERO,
#                 "total_general": self.ZERO,
#             }
#         return comptes
#
#     def _entry(self, comptes, code, label=None, simple_label=None, account_id=None):
#         key = code or "NON_VENTILE"
#         if key not in comptes:
#             default_label = (
#                 "Non ventilé (sans compte PCG)"
#                 if key == "NON_VENTILE"
#                 else (label or "Compte inconnu")
#             )
#             comptes[key] = {
#                 "account_id": account_id,
#                 "code": key,
#                 "label": default_label,
#                 "simple_label": simple_label or default_label,
#                 "help_text": "",
#                 "classe": key[0] if key and key[0].isdigit() else "",
#                 "nature": self._nature(key),
#                 "total_transactions": self.ZERO,
#                 "total_factures_recues": self.ZERO,
#                 "total_factures_emises": self.ZERO,
#                 "total_ndf": self.ZERO,
#                 "total_defraiements": self.ZERO,
#                 "total_recus_fiscaux": self.ZERO,
#                 "total_general": self.ZERO,
#             }
#         return comptes[key]
#
#     def agreger_par_compte(self):
#         from defraiement.models import NoteDeFrais, Reunion
#         comptes = self._init_comptes()
#         acc_vals = ("account_id", "account__code", "account__label", "account__simple_label")
#
#         if not self.budget_ids and not self.projet_ids:
#             return {}
#
#         # 1. Transactions directes (hors transferts)
#         if self.budget_ids:
#             tx_rows = (
#                 Transaction.objects.filter(self._q_annee("date"), budget_id__in=self.budget_ids)
#                 .exclude(type_transaction="TRANSFERT")
#                 .values(*acc_vals)
#                 .annotate(total=Sum("montant"))
#             )
#             for r in tx_rows:
#                 e = self._entry(
#                     comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
#                 )
#                 e["total_transactions"] += self._d(r["total"])
#
#         if self.projet_ids:
#             # 2. Factures reçues (hors annulées)
#             fr_rows = (
#                 FactureRecue.objects.filter(self._q_annee("date_echeance"), projet_id__in=self.projet_ids)
#                 .exclude(statut=FactureRecueStatus.ANNULEE)
#                 .values(*acc_vals)
#                 .annotate(total=Sum("montant"))
#             )
#             for r in fr_rows:
#                 e = self._entry(
#                     comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
#                 )
#                 e["total_factures_recues"] += self._d(r["total"])
#
#             # 3. Factures émises via FactureItem (hors DRAFT / REJECTED)
#             fi_rows = (
#                 FactureItem.objects.filter(
#                     self._q_annee("facture__date_echeance"),
#                     facture__projet_id__in=self.projet_ids,
#                 )
#                 .exclude(facture__status__in=[DocumentStatus.DRAFT, DocumentStatus.REJECTED])
#                 .values(*acc_vals)
#                 .annotate(total=Sum(F("quantity") * F("unit_price")))
#             )
#             for r in fi_rows:
#                 e = self._entry(
#                     comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
#                 )
#                 e["total_factures_emises"] += self._d(r["total"])
#
#         # 4 & 5. NDF et Défraiements km uniquement sur budgets globaux projet
#         projets_globaux_ids = list(self.budgets_globaux_par_projet.keys())
#         if projets_globaux_ids:
#             ndf_rows = (
#                 NoteDeFrais.objects.filter(self._q_annee("date_note"), projet_id__in=projets_globaux_ids)
#                 .values(*acc_vals)
#                 .annotate(total=Sum("montant"))
#             )
#             for r in ndf_rows:
#                 e = self._entry(
#                     comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
#                 )
#                 e["total_ndf"] += self._d(r["total"])
#
#             km_rows = (
#                 Reunion.objects.filter(self._q_annee("start_time"), projet_id__in=projets_globaux_ids)
#                 .values("projet_id", *acc_vals)
#                 .annotate(total_km=Sum("distance_km"))
#             )
#             for r in km_rows:
#                 bp = self.budgets_globaux_par_projet.get(r["projet_id"])
#                 if not bp:
#                     continue
#                 montant_km = (self._d(r["total_km"]) * self._d(bp.coef_km)).quantize(Decimal("0.01"))
#                 code = r["account__code"] or "625"
#                 e = self._entry(
#                     comptes,
#                     code,
#                     r["account__label"] or "Déplacements, missions et réceptions",
#                     r["account__simple_label"],
#                     r["account_id"],
#                 )
#                 e["total_defraiements"] += montant_km
#
#         # 6. Optionnel : Reçus fiscaux
#         if self.inclure_recus_fiscaux and self.budgets_projets:
#             asso_ids = list({
#                 bp.projet.asso_id for bp in self.budgets_projets if bp.projet_id and bp.projet.asso_id
#             })
#             if asso_ids:
#                 rf_rows = (
#                     RecuFiscal.objects.filter(self._q_annee("date"), asso_id__in=asso_ids)
#                     .values(*acc_vals)
#                     .annotate(total=Sum("montant"))
#                 )
#                 for r in rf_rows:
#                     e = self._entry(
#                         comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
#                     )
#                     e["total_recus_fiscaux"] += self._d(r["total"])
#
#         resultat = {}
#         for code in sorted(comptes.keys(), key=lambda c: (c == "NON_VENTILE", c)):
#             e = comptes[code]
#             e["total_general"] = (
#                 e["total_transactions"]
#                 + e["total_factures_recues"]
#                 + e["total_factures_emises"]
#                 + e["total_ndf"]
#                 + e["total_defraiements"]
#                 + e["total_recus_fiscaux"]
#             )
#             if code != "NON_VENTILE" or e["total_general"] != self.ZERO:
#                 resultat[code] = e
#
#         return resultat
#
#     def _agregats_par_budget_et_projet(self):
#         """Pré-calcule en SQL les montants par budget et par projet pour éviter les appels répétés."""
#         from defraiement.models import NoteDeFrais, Reunion
#         tx_recettes = {}
#         tx_depenses = {}
#         tx_emis = {}
#         tx_recus = {}
#
#         if self.budget_ids:
#             for r in (
#                 Transaction.objects.filter(self._q_annee("date"), budget_id__in=self.budget_ids)
#                 .values("budget_id", "type_transaction")
#                 .annotate(total=Sum("montant"))
#             ):
#                 bid = r["budget_id"]
#                 val = self._d(r["total"])
#                 tt = r["type_transaction"]
#                 if tt == "RECETTE":
#                     tx_recettes[bid] = tx_recettes.get(bid, self.ZERO) + val
#                 elif tt == "DEPENSE":
#                     tx_depenses[bid] = tx_depenses.get(bid, self.ZERO) + val
#                 elif tt == "TRANSFERT":
#                     tx_emis[bid] = tx_emis.get(bid, self.ZERO) + val
#
#             for r in (
#                 Transaction.objects.filter(self._q_annee("date"), budget_destination_id__in=self.budget_ids)
#                 .filter(type_transaction="TRANSFERT")
#                 .values("budget_destination_id")
#                 .annotate(total=Sum("montant"))
#             ):
#                 bid = r["budget_destination_id"]
#                 tx_recus[bid] = tx_recus.get(bid, self.ZERO) + self._d(r["total"])
#
#         fr_total = {}
#         fr_nonpayees = {}
#         fe_total = {}
#         fe_nonpayees = {}
#
#         if self.projet_ids:
#             for r in (
#                 FactureRecue.objects.filter(self._q_annee("date_echeance"), projet_id__in=self.projet_ids)
#                 .exclude(statut=FactureRecueStatus.ANNULEE)
#                 .values("projet_id", "statut")
#                 .annotate(total=Sum("montant"))
#             ):
#                 pid = r["projet_id"]
#                 val = self._d(r["total"])
#                 fr_total[pid] = fr_total.get(pid, self.ZERO) + val
#                 if r["statut"] == FactureRecueStatus.RECUE:
#                     fr_nonpayees[pid] = fr_nonpayees.get(pid, self.ZERO) + val
#
#             for r in (
#                 FactureItem.objects.filter(
#                     self._q_annee("facture__date_echeance"),
#                     facture__projet_id__in=self.projet_ids,
#                 )
#                 .exclude(facture__status__in=[DocumentStatus.DRAFT, DocumentStatus.REJECTED])
#                 .values("facture__projet_id", "facture__status")
#                 .annotate(total=Sum(F("quantity") * F("unit_price")))
#             ):
#                 pid = r["facture__projet_id"]
#                 val = self._d(r["total"])
#                 fe_total[pid] = fe_total.get(pid, self.ZERO) + val
#                 if r["facture__status"] != DocumentStatus.PAID:
#                     fe_nonpayees[pid] = fe_nonpayees.get(pid, self.ZERO) + val
#
#         ndf_by_projet = {}
#         km_by_projet = {}
#         projets_globaux_ids = list(self.budgets_globaux_par_projet.keys())
#
#         if projets_globaux_ids:
#             for r in (
#                 NoteDeFrais.objects.filter(self._q_annee("date_note"), projet_id__in=projets_globaux_ids)
#                 .values("projet_id")
#                 .annotate(total=Sum("montant"))
#             ):
#                 ndf_by_projet[r["projet_id"]] = self._d(r["total"])
#
#             for r in (
#                 Reunion.objects.filter(self._q_annee("start_time"), projet_id__in=projets_globaux_ids)
#                 .values("projet_id")
#                 .annotate(total_km=Sum("distance_km"))
#             ):
#                 pid = r["projet_id"]
#                 bp = self.budgets_globaux_par_projet.get(pid)
#                 if bp:
#                     km_by_projet[pid] = (self._d(r["total_km"]) * self._d(bp.coef_km)).quantize(Decimal("0.01"))
#
#         return {
#             "tx_recettes": tx_recettes,
#             "tx_depenses": tx_depenses,
#             "tx_emis": tx_emis,
#             "tx_recus": tx_recus,
#             "fr_total": fr_total,
#             "fr_nonpayees": fr_nonpayees,
#             "fe_total": fe_total,
#             "fe_nonpayees": fe_nonpayees,
#             "ndf_by_projet": ndf_by_projet,
#             "km_by_projet": km_by_projet,
#         }
#
#     def get_bilan_global(self):
#         comptes = self.agreger_par_compte()
#         agg = self._agregats_par_budget_et_projet()
#
#         total_produits = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "PRODUIT"),
#             self.ZERO,
#         )
#         total_charges = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CHARGE"),
#             self.ZERO,
#         )
#         total_contributions_86 = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_CHARGE"),
#             self.ZERO,
#         )
#         total_contributions_87 = sum(
#             (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_PRODUIT"),
#             self.ZERO,
#         )
#         total_non_ventile = (
#             comptes["NON_VENTILE"]["total_general"] if "NON_VENTILE" in comptes else self.ZERO
#         )
#
#         detail_budgets = []
#         total_recettes_nonpayees = self.ZERO
#         total_depenses_nonpayees = self.ZERO
#         total_transferts_emis = self.ZERO
#         total_transferts_recus = self.ZERO
#
#         for bp in self.budgets_projets:
#             bid = bp.id
#             pid = bp.projet_id
#
#             t_emis = agg["tx_emis"].get(bid, self.ZERO)
#             t_recus = agg["tx_recus"].get(bid, self.ZERO)
#             total_transferts_emis += t_emis
#             total_transferts_recus += t_recus
#
#             rec = (
#                 agg["tx_recettes"].get(bid, self.ZERO)
#                 + t_recus
#                 + agg["fe_total"].get(pid, self.ZERO)
#             )
#
#             ndf_val = agg["ndf_by_projet"].get(pid, self.ZERO) if bp.budget_global_projet else self.ZERO
#             km_val = agg["km_by_projet"].get(pid, self.ZERO) if bp.budget_global_projet else self.ZERO
#
#             dep = (
#                 agg["tx_depenses"].get(bid, self.ZERO)
#                 + t_emis
#                 + agg["fr_total"].get(pid, self.ZERO)
#                 + ndf_val
#                 + km_val
#             )
#
#             rec_np = agg["fe_nonpayees"].get(pid, self.ZERO)
#             dep_np = agg["fr_nonpayees"].get(pid, self.ZERO)
#
#             total_recettes_nonpayees += rec_np
#             total_depenses_nonpayees += dep_np
#
#             detail_budgets.append({
#                 "budget_projet": bp,
#                 "projet": bp.projet,
#                 "recettes": rec,
#                 "depenses": dep,
#                 "solde": rec - dep,
#                 "recettes_nonpayees": rec_np,
#                 "depenses_nonpayees": dep_np,
#             })
#
#         return {
#             "annee": self.annee,
#             "par_compte": comptes,
#             "totaux": {
#                 "total_recettes": total_produits,
#                 "total_depenses": total_charges,
#                 "resultat_net": total_produits - total_charges,
#                 "contributions_volontaires_86": total_contributions_86,
#                 "contributions_volontaires_87": total_contributions_87,
#                 "non_ventile": total_non_ventile,
#                 "recettes_nonpayees": total_recettes_nonpayees,
#                 "depenses_nonpayees": total_depenses_nonpayees,
#                 "transferts_emis": total_transferts_emis,
#                 "transferts_recus": total_transferts_recus,
#                 "transferts_nets": total_transferts_recus - total_transferts_emis,
#             },
#             "par_budget_projet": detail_budgets,
#         }
#
class BilanComptableGlobal:
    """Agrégateur comptable global : factures et défraiements km comptés uniquement sur budget_global_projet=True."""

    ZERO = Decimal("0.00")

    def __init__(self, budget_cercle, annee=None, inclure_recus_fiscaux=False):
        self.budget_cercle = budget_cercle
        self.annee = annee
        self.inclure_recus_fiscaux = inclure_recus_fiscaux

        self.budgets_projets = list(
            budget_cercle.budgetprojets.select_related("projet", "projet__asso").all()
        )
        self.budget_ids = [bp.id for bp in self.budgets_projets]
        self.projet_ids = list({bp.projet_id for bp in self.budgets_projets if bp.projet_id})

        self.budgets_globaux_par_projet = {
            bp.projet_id: bp
            for bp in self.budgets_projets
            if bp.budget_global_projet and bp.projet_id
        }
        # Périmètre strict : uniquement les projets liés à un BudgetProjet avec budget_global_projet=True
        self.projets_globaux_ids = list(self.budgets_globaux_par_projet.keys())

    @classmethod
    def _d(cls, val):
        if val is None:
            return cls.ZERO
        return val if isinstance(val, Decimal) else Decimal(str(val))

    def _q_annee(self, field_name):
        if not self.annee:
            return Q()
        return Q(**{f"{field_name}__year": self.annee})

    @staticmethod
    def _nature(code):
        if not code or not code[0].isdigit():
            return "AUTRE"
        if code.startswith("7"):
            return "PRODUIT"
        if code.startswith("6"):
            return "CHARGE"
        if code.startswith("87"):
            return "CONTRIBUTION_PRODUIT"
        if code.startswith("86"):
            return "CONTRIBUTION_CHARGE"
        return "AUTRE"

    def _init_comptes(self):
        comptes = {}
        qs = Account.objects.only(
            "id", "code", "label", "simple_label", "help_text", "direction", "is_active"
        ).order_by("code")
        for acc in qs:
            comptes[acc.code] = {
                "account_id": acc.id,
                "code": acc.code,
                "label": acc.label,
                "simple_label": acc.simple_label or acc.label,
                "help_text": acc.help_text,
                "classe": acc.code[0] if acc.code and acc.code[0].isdigit() else "",
                "nature": self._nature(acc.code),
                "total_transactions": self.ZERO,
                "total_factures_recues": self.ZERO,
                "total_factures_emises": self.ZERO,
                "total_ndf": self.ZERO,
                "total_defraiements": self.ZERO,
                "total_recus_fiscaux": self.ZERO,
                "total_general": self.ZERO,
            }
        return comptes

    def _entry(self, comptes, code, label=None, simple_label=None, account_id=None):
        key = code or "NON_VENTILE"
        if key not in comptes:
            default_label = (
                "Non ventilé (sans compte PCG)"
                if key == "NON_VENTILE"
                else (label or "Compte inconnu")
            )
            comptes[key] = {
                "account_id": account_id,
                "code": key,
                "label": default_label,
                "simple_label": simple_label or default_label,
                "help_text": "",
                "classe": key[0] if key and key[0].isdigit() else "",
                "nature": self._nature(key),
                "total_transactions": self.ZERO,
                "total_factures_recues": self.ZERO,
                "total_factures_emises": self.ZERO,
                "total_ndf": self.ZERO,
                "total_defraiements": self.ZERO,
                "total_recus_fiscaux": self.ZERO,
                "total_general": self.ZERO,
            }
        return comptes[key]

    def agreger_par_compte(self):
        from defraiement.models import NoteDeFrais, Reunion
        comptes = self._init_comptes()
        acc_vals = ("account_id", "account__code", "account__label", "account__simple_label")

        if not self.budget_ids and not self.projets_globaux_ids:
            return {}

        # 1. Transactions directes sur tous les budgets du cercle (hors transferts)
        if self.budget_ids:
            tx_rows = (
                Transaction.objects.filter(self._q_annee("date"), budget_id__in=self.budget_ids)
                .exclude(type_transaction="TRANSFERT")
                .values(*acc_vals)
                .annotate(total=Sum("montant"))
            )
            for r in tx_rows:
                e = self._entry(
                    comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
                )
                e["total_transactions"] += self._d(r["total"])

        # 2, 3, 4, 5. Factures reçues, Factures émises, NDF et Défraiements km
        # -> UNIQUEMENT sur les projets avec budget_global_projet=True
        if self.projets_globaux_ids:
            fr_rows = (
                FactureRecue.objects.filter(
                    self._q_annee("date_echeance"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .exclude(statut=FactureRecueStatus.ANNULEE)
                .values(*acc_vals)
                .annotate(total=Sum("montant"))
            )
            for r in fr_rows:
                e = self._entry(
                    comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
                )
                e["total_factures_recues"] += self._d(r["total"])

            fi_rows = (
                FactureItem.objects.filter(
                    self._q_annee("facture__date_echeance"),
                    facture__projet_id__in=self.projets_globaux_ids,
                )
                .exclude(facture__status__in=[DocumentStatus.DRAFT, DocumentStatus.REJECTED])
                .values(*acc_vals)
                .annotate(total=Sum(F("quantity") * F("unit_price")))
            )
            for r in fi_rows:
                e = self._entry(
                    comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
                )
                e["total_factures_emises"] += self._d(r["total"])

            ndf_rows = (
                NoteDeFrais.objects.filter(
                    self._q_annee("date_note"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .values(*acc_vals)
                .annotate(total=Sum("montant"))
            )
            for r in ndf_rows:
                e = self._entry(
                    comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
                )
                e["total_ndf"] += self._d(r["total"])

            km_rows = (
                Reunion.objects.filter(
                    self._q_annee("start_time"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .values("projet_id", *acc_vals)
                .annotate(total_km=Sum("distance_km"))
            )
            for r in km_rows:
                bp = self.budgets_globaux_par_projet.get(r["projet_id"])
                if not bp:
                    continue
                montant_km = (self._d(r["total_km"]) * self._d(bp.coef_km)).quantize(Decimal("0.01"))
                code = r["account__code"] or "625"
                e = self._entry(
                    comptes,
                    code,
                    r["account__label"] or "Déplacements, missions et réceptions",
                    r["account__simple_label"],
                    r["account_id"],
                )
                e["total_defraiements"] += montant_km

        # 6. Optionnel : Reçus fiscaux
        if self.inclure_recus_fiscaux and self.budgets_projets:
            asso_ids = list({
                bp.projet.asso_id for bp in self.budgets_projets if bp.projet_id and bp.projet.asso_id
            })
            if asso_ids:
                rf_rows = (
                    RecuFiscal.objects.filter(self._q_annee("date"), asso_id__in=asso_ids)
                    .values(*acc_vals)
                    .annotate(total=Sum("montant"))
                )
                for r in rf_rows:
                    e = self._entry(
                        comptes, r["account__code"], r["account__label"], r["account__simple_label"], r["account_id"]
                    )
                    e["total_recus_fiscaux"] += self._d(r["total"])

        resultat = {}
        for code in sorted(comptes.keys(), key=lambda c: (c == "NON_VENTILE", c)):
            e = comptes[code]
            e["total_general"] = (
                e["total_transactions"]
                + e["total_factures_recues"]
                + e["total_factures_emises"]
                + e["total_ndf"]
                + e["total_defraiements"]
                + e["total_recus_fiscaux"]
            )
            if code != "NON_VENTILE" or e["total_general"] != self.ZERO:
                resultat[code] = e

        return resultat

    def _agregats_par_budget_et_projet(self):
        from defraiement.models import NoteDeFrais, Reunion
        tx_recettes = {}
        tx_depenses = {}
        tx_emis = {}
        tx_recus = {}

        if self.budget_ids:
            for r in (
                Transaction.objects.filter(self._q_annee("date"), budget_id__in=self.budget_ids)
                .values("budget_id", "type_transaction")
                .annotate(total=Sum("montant"))
            ):
                bid = r["budget_id"]
                val = self._d(r["total"])
                tt = r["type_transaction"]
                if tt == "RECETTE":
                    tx_recettes[bid] = tx_recettes.get(bid, self.ZERO) + val
                elif tt == "DEPENSE":
                    tx_depenses[bid] = tx_depenses.get(bid, self.ZERO) + val
                elif tt == "TRANSFERT":
                    tx_emis[bid] = tx_emis.get(bid, self.ZERO) + val

            for r in (
                Transaction.objects.filter(self._q_annee("date"), budget_destination_id__in=self.budget_ids)
                .filter(type_transaction="TRANSFERT")
                .values("budget_destination_id")
                .annotate(total=Sum("montant"))
            ):
                bid = r["budget_destination_id"]
                tx_recus[bid] = tx_recus.get(bid, self.ZERO) + self._d(r["total"])

        fr_total = {}
        fr_nonpayees = {}
        fe_total = {}
        fe_nonpayees = {}
        ndf_by_projet = {}
        km_by_projet = {}

        # Factures, NDF et défraiements km comptés uniquement pour budget_global_projet=True
        if self.projets_globaux_ids:
            for r in (
                FactureRecue.objects.filter(
                    self._q_annee("date_echeance"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .exclude(statut=FactureRecueStatus.ANNULEE)
                .values("projet_id", "statut")
                .annotate(total=Sum("montant"))
            ):
                pid = r["projet_id"]
                val = self._d(r["total"])
                fr_total[pid] = fr_total.get(pid, self.ZERO) + val
                if r["statut"] == FactureRecueStatus.RECUE:
                    fr_nonpayees[pid] = fr_nonpayees.get(pid, self.ZERO) + val

            for r in (
                FactureItem.objects.filter(
                    self._q_annee("facture__date_echeance"),
                    facture__projet_id__in=self.projets_globaux_ids,
                )
                .exclude(facture__status__in=[DocumentStatus.DRAFT, DocumentStatus.REJECTED])
                .values("facture__projet_id", "facture__status")
                .annotate(total=Sum(F("quantity") * F("unit_price")))
            ):
                pid = r["facture__projet_id"]
                val = self._d(r["total"])
                fe_total[pid] = fe_total.get(pid, self.ZERO) + val
                if r["facture__status"] != DocumentStatus.PAID:
                    fe_nonpayees[pid] = fe_nonpayees.get(pid, self.ZERO) + val

            for r in (
                NoteDeFrais.objects.filter(
                    self._q_annee("date_note"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .values("projet_id")
                .annotate(total=Sum("montant"))
            ):
                ndf_by_projet[r["projet_id"]] = self._d(r["total"])

            for r in (
                Reunion.objects.filter(
                    self._q_annee("start_time"),
                    projet_id__in=self.projets_globaux_ids,
                )
                .values("projet_id")
                .annotate(total_km=Sum("distance_km"))
            ):
                pid = r["projet_id"]
                bp = self.budgets_globaux_par_projet.get(pid)
                if bp:
                    km_by_projet[pid] = (self._d(r["total_km"]) * self._d(bp.coef_km)).quantize(Decimal("0.01"))

        return {
            "tx_recettes": tx_recettes,
            "tx_depenses": tx_depenses,
            "tx_emis": tx_emis,
            "tx_recus": tx_recus,
            "fr_total": fr_total,
            "fr_nonpayees": fr_nonpayees,
            "fe_total": fe_total,
            "fe_nonpayees": fe_nonpayees,
            "ndf_by_projet": ndf_by_projet,
            "km_by_projet": km_by_projet,
        }

    def get_bilan_global(self):
        comptes = self.agreger_par_compte()
        agg = self._agregats_par_budget_et_projet()

        total_produits = sum(
            (c["total_general"] for c in comptes.values() if c["nature"] == "PRODUIT"),
            self.ZERO,
        )
        total_charges = sum(
            (c["total_general"] for c in comptes.values() if c["nature"] == "CHARGE"),
            self.ZERO,
        )
        total_contributions_86 = sum(
            (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_CHARGE"),
            self.ZERO,
        )
        total_contributions_87 = sum(
            (c["total_general"] for c in comptes.values() if c["nature"] == "CONTRIBUTION_PRODUIT"),
            self.ZERO,
        )
        total_non_ventile = (
            comptes["NON_VENTILE"]["total_general"] if "NON_VENTILE" in comptes else self.ZERO
        )

        detail_budgets = []
        total_recettes_nonpayees = self.ZERO
        total_depenses_nonpayees = self.ZERO
        total_transferts_emis = self.ZERO
        total_transferts_recus = self.ZERO

        for bp in self.budgets_projets:
            bid = bp.id
            pid = bp.projet_id
            est_budget_global = bool(bp.budget_global_projet)

            t_emis = agg["tx_emis"].get(bid, self.ZERO)
            t_recus = agg["tx_recus"].get(bid, self.ZERO)
            total_transferts_emis += t_emis
            total_transferts_recus += t_recus

            fe_val = agg["fe_total"].get(pid, self.ZERO) if est_budget_global else self.ZERO
            fr_val = agg["fr_total"].get(pid, self.ZERO) if est_budget_global else self.ZERO
            ndf_val = agg["ndf_by_projet"].get(pid, self.ZERO) if est_budget_global else self.ZERO
            km_val = agg["km_by_projet"].get(pid, self.ZERO) if est_budget_global else self.ZERO

            rec = agg["tx_recettes"].get(bid, self.ZERO) + t_recus + fe_val
            dep = agg["tx_depenses"].get(bid, self.ZERO) + t_emis + fr_val + ndf_val + km_val

            rec_np = agg["fe_nonpayees"].get(pid, self.ZERO) if est_budget_global else self.ZERO
            dep_np = agg["fr_nonpayees"].get(pid, self.ZERO) if est_budget_global else self.ZERO

            total_recettes_nonpayees += rec_np
            total_depenses_nonpayees += dep_np

            detail_budgets.append({
                "budget_projet": bp,
                "projet": bp.projet,
                "recettes": rec,
                "depenses": dep,
                "solde": rec - dep,
                "recettes_nonpayees": rec_np,
                "depenses_nonpayees": dep_np,
            })

        total_factures_emises = sum(
            (
                agg["fe_total"].get(bp.projet_id, self.ZERO)
                for bp in self.budgets_projets
                if bp.budget_global_projet and bp.projet_id
            ),
            self.ZERO,
        )
        total_factures_recues = sum(
            (
                agg["fr_total"].get(bp.projet_id, self.ZERO)
                for bp in self.budgets_projets
                if bp.budget_global_projet and bp.projet_id
            ),
            self.ZERO,
        )
        total_defraiements_km = sum(
            (
                agg["km_by_projet"].get(bp.projet_id, self.ZERO)
                for bp in self.budgets_projets
                if bp.budget_global_projet and bp.projet_id
            ),
            self.ZERO,
        )
        total_notes_de_frais = sum(
            (
                agg["ndf_by_projet"].get(bp.projet_id, self.ZERO)
                for bp in self.budgets_projets
                if bp.budget_global_projet and bp.projet_id
            ),
            self.ZERO,
        )
        return {
            "annee": self.annee,
            "par_compte": comptes,
            "totaux": {
                "total_recettes": total_produits,
                "total_depenses": total_charges,
                "resultat_net": total_produits - total_charges,
                "contributions_volontaires_86": total_contributions_86,
                "contributions_volontaires_87": total_contributions_87,
                "non_ventile": total_non_ventile,
                "recettes_nonpayees": total_recettes_nonpayees,
                "depenses_nonpayees": total_depenses_nonpayees,
                "transferts_emis": total_transferts_emis,
                "transferts_recus": total_transferts_recus,
                "transferts_nets": total_transferts_recus - total_transferts_emis,
                "defraiements_km": total_defraiements_km,
                "notes_de_frais": total_notes_de_frais,
                "factures_emises": total_factures_emises,
                "factures_recues": total_factures_recues,
            },
            "par_budget_projet": detail_budgets,
        }

class BilanTousCercles:
    """Consolide le bilan comptable de tous les BudgetCercle (Option 2 — compte Account unifié)."""

    ZERO = Decimal("0.00")

    def __init__(self, cercles=None, annee=None, inclure_recus_fiscaux=False):
        self.annee = annee
        self.inclure_recus_fiscaux = inclure_recus_fiscaux

        if cercles is not None:
            self.cercles = list(cercles)
        else:
            self.cercles = list(BudgetCercle.objects.select_related("cercle").order_by("titre"))

    @classmethod
    def _d(cls, val):
        if val is None:
            return cls.ZERO
        return val if isinstance(val, Decimal) else Decimal(str(val))

    def get_bilan(self):
        par_cercle = []
        comptes_consolides = {}

        totaux_generaux = {
            "total_recettes": self.ZERO,
            "total_depenses": self.ZERO,
            "resultat_net": self.ZERO,
            "contributions_volontaires_86": self.ZERO,
            "contributions_volontaires_87": self.ZERO,
            "non_ventile": self.ZERO,
            "recettes_nonpayees": self.ZERO,
            "depenses_nonpayees": self.ZERO,
            "transferts_emis": self.ZERO,
            "transferts_recus": self.ZERO,
            "transferts_nets": self.ZERO,
            "defraiements_km": self.ZERO,
            "notes_de_frais": self.ZERO,
            "factures_recues": self.ZERO,
            "factures_emises": self.ZERO,
        }

        for bc in self.cercles:
            bilan_cercle = BilanComptableGlobal(
                bc,
                annee=self.annee,
                inclure_recus_fiscaux=self.inclure_recus_fiscaux,
            ).get_bilan_global()

            t = bilan_cercle["totaux"]
            par_cercle.append({
                "budget_cercle": bc,
                "cercle": bc.cercle,
                "totaux": t,
                "par_compte": bilan_cercle["par_compte"],
                "par_budget_projet": bilan_cercle["par_budget_projet"],
            })

            # Cumul des totaux globaux
            for key in (
                    "total_recettes",
                    "total_depenses",
                    "resultat_net",
                    "contributions_volontaires_86",
                    "contributions_volontaires_87",
                    "non_ventile",
                    "recettes_nonpayees",
                    "depenses_nonpayees",
                    "transferts_emis",
                    "transferts_recus",
                    "defraiements_km",
                    "notes_de_frais",
                    "factures_recues",
                    "factures_emises",
            ):
                totaux_generaux[key] += self._d(t.get(key))

            # Consolidation ligne par compte PCG
            for code, ligne in bilan_cercle["par_compte"].items():
                if code not in comptes_consolides:
                    comptes_consolides[code] = {
                        "account_id": ligne["account_id"],
                        "code": ligne["code"],
                        "label": ligne["label"],
                        "simple_label": ligne["simple_label"],
                        "help_text": ligne.get("help_text", ""),
                        "classe": ligne["classe"],
                        "nature": ligne["nature"],
                        "total_transactions": self.ZERO,
                        "total_factures_recues": self.ZERO,
                        "total_factures_emises": self.ZERO,
                        "total_ndf": self.ZERO,
                        "total_defraiements": self.ZERO,
                        "total_recus_fiscaux": self.ZERO,
                        "total_general": self.ZERO,
                    }

                cible = comptes_consolides[code]
                for champ in (
                    "total_transactions",
                    "total_factures_recues",
                    "total_factures_emises",
                    "total_ndf",
                    "total_defraiements",
                    "total_recus_fiscaux",
                    "total_general",
                ):
                    cible[champ] += self._d(ligne.get(champ))

        totaux_generaux["transferts_nets"] = (
            totaux_generaux["transferts_recus"] - totaux_generaux["transferts_emis"]
        )

        comptes_tries = {
            code: comptes_consolides[code]
            for code in sorted(comptes_consolides.keys(), key=lambda c: (c == "NON_VENTILE", c))
        }

        return {
            "annee": self.annee,
            "nb_cercles": len(self.cercles),
            "par_cercle": par_cercle,
            "par_compte": comptes_tries,
            "totaux": totaux_generaux,
        }