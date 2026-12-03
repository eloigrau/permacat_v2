from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from blog.models import Cercle, Projet
from bourseLibre.models import Asso
from django.urls import reverse
from decimal import Decimal
from django.db import models, transaction
from django.utils import timezone
from bourseLibre.utils import slugify_pcat_mini
from django.db.models import Q

from django.db.models import Sum


def get_upload_path(instance, filename):
    name, ext = filename.split('.')
    file_path = 'documents/{asso}/compta/{name}.{ext}'.format(
         asso=instance.asso.slug, name=name, ext=ext)
    return file_path

def facture_get_upload_path(instance, filename):
    splitted = filename.split('.')
    if len(splitted) == 2:
        name, ext = splitted[0], splitted[1]
    elif len(splitted) > 2:
        name, ext = splitted[:-1], splitted[-1]
    else:
        name, ext = splitted, "pdf"
    file_path = 'documents/{asso}/{annee}/compta/factures_emises/{name}.{ext}'.format(
         asso=instance.asso.slug, annee=instance.annee.year, name=name, ext=ext)
    return file_path

def facturerecue_get_upload_path(instance, filename):
    splitted = filename.split('.')
    if len(splitted) == 2:
        name, ext = splitted[0], splitted[1]
    elif len(splitted) > 2:
        name, ext = splitted[:-1], splitted[-1]
    else:
        name, ext = splitted, "jpg"
    file_path = 'documents/{asso}/{annee}/compta/factures_recues/{name}.{ext}'.format(
         asso=instance.asso.slug, annee=instance.date_echeance.year, name=name, ext=ext)
    return file_path

class BudgetCercle(models.Model):
    titre = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    cercle = models.ForeignKey(Cercle, on_delete=models.CASCADE, null=True, related_name='budget_cercle')
    slug = models.SlugField(max_length=100)

    def __str__(self):
        return self.titre

    @property
    def get_absolute_url(self):
        return reverse('compta:tableau_de_bord',)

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


class BudgetProjet(models.Model):
    budget_cercle = models.ForeignKey(BudgetCercle, on_delete=models.CASCADE, related_name='budgetprojets')
    projet = models.ForeignKey(Projet, on_delete=models.CASCADE, related_name='projet_budget', null=False)
    titre = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    actif = models.BooleanField(default=True)
    slug = models.SlugField(max_length=100)
    coef_km = models.DecimalField(verbose_name="Coefficient du defraiement km", max_digits=5, decimal_places=3, default=0.6)

    budget_global_projet = models.BooleanField(verbose_name="Budget global du projet (celui qui paye les defraiements et notes de frais)", default=False)
    budget_global_asso = models.BooleanField(verbose_name="Budget global du Groupe (celui qui prend en charge les frais généraux)", default=False)

    def __str__(self):
        return f"{self.titre}* (Projet : {self.projet.titre})" if self.budget_global_projet else f"{self.titre} (Projet : {self.projet.titre})"

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude=exclude)
        if self.projet and self.budget_global_asso:
            # on verifie que le groupe n'a pas deja un autre budget qui est global
            b = BudgetProjet.objects.exclude(projet=self.projet).filter(projet__asso=self.projet.asso, budget_global_asso=True)
            if b and b[0] != self.projet:
                raise ValidationError("Il ne peut y avoir qu'un seul budget global pour le collectif " + str(self.projet) + " ( " + str(b) + " )")

        if self.projet and self.budget_global_projet:
            # on verifie que le projet n'a pas deja un autre budget qui est global et qui comptabilise les defraiements
            b = BudgetProjet.objects.filter(projet=self.projet, budget_global_projet=True)
            if b and b[0] != self.projet:
                raise ValidationError("Il ne peut y avoir qu'un seul budget global pour le projet " + str(self.projet) + " ( " + str(b) + " )")

    @property
    def asso(self):
        return self.projet.asso

    @property
    def get_titre(self):
        return self.titre

    def get_absolute_url(self):
        return reverse('compta:detail_budget', kwargs={'budget_id':self.id})

    def get_factures_recues(self, annee=None):
        if not hasattr(self, 'facturesrecues'):
            #total des facts reçues (pas encore payées) et payées
            if annee:
                self.facturesrecues = self.projet.facture_recue.exclude(statut='ANNULEE').filter(date_echeance__year=annee)
            else:
                self.facturesrecues = self.projet.facture_recue.exclude(statut='ANNULEE')
            self.facturesrecues_total = self.facturesrecues.aggregate(total=Sum('montant'))["total"] or 0.0
        return self.facturesrecues

    def get_total_factures_recues(self, annee=None):
        if not hasattr(self, 'facturesrecues_total'):
            self.get_factures_recues(annee)
        return self.facturesrecues_total

    def get_total_factures_recues_nonpayees(self, annee=None):
        if annee:
            return self.facturesrecues.filter(statut='RECUES', date_echeance__year=annee).aggregate(total=Sum('montant'))["total"] or 0.0
        return self.facturesrecues.filter(statut='RECUES').aggregate(total=Sum('montant'))["total"] or 0.0


    def get_factures_emises(self, annee=None):
        if not hasattr(self, 'facturesemises'):
            #total des facts reçues (pas encore payées) et payées
            if not self.projet:
                self.facturesemises = Facture.objects.none()
            else:
                if annee:
                    self.facturesemises = self.projet.facture_emise.filter(date_echeance__year=annee).exclude(Q(status='REJECTED') | Q(status='DRAFT'))
                else:
                    self.facturesemises = self.projet.facture_emise.exclude(Q(status='REJECTED')|Q(status='DRAFT'))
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
            else:
                return self.projet.defraiement_km.all()
        return self.projet.defraiement_km.none()


    def total_recettes(self, annee=None):
        # Recettes classiques + Transferts reçus en tant que destination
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
        # Dépenses classiques + Transferts émis (l'argent sort du projet)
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
        # Dépenses classiques + Transferts émis (l'argent sort du projet)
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

    #def ecart_previsionnel(self):
    #    """Différence entre le prévisionnel et les dépenses réelles totales."""
    #    return float(self.budget_previsionnel) - self.total_depenses()


class Transaction(models.Model):
    TYPE_CHOICES = [
        ('RECETTE', 'Recette'),
        ('DEPENSE', 'Dépense'),
        ('TRANSFERT', 'Transfert sortant (vers un autre projet)'),
    ]

    # Le projet principal est le projet d'origine (celui qui paie ou encaisse)
    budget = models.ForeignKey(BudgetProjet, on_delete=models.CASCADE, related_name='transactions')

    # Champ requis uniquement en cas de TRANSFERT
    budget_destination = models.ForeignKey(
        BudgetProjet,
        on_delete=models.SET_NULL,
        related_name='transferts_recus',
        blank=True,
        null=True,
        help_text="Sélectionner uniquement s'il s'agit d'un transfert"
    )

    type_transaction = models.CharField(max_length=10, choices=TYPE_CHOICES)
    libelle = models.CharField(max_length=200, verbose_name="Libellé" )
    montant = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0.01)])
    date = models.DateField()
    description = models.TextField(blank=True, null=True)

    def clean(self):
        """Validation personnalisée de la cohérence des transferts."""
        super().clean()
        if self.type_transaction == 'TRANSFERT':
            if not self.budget_destination:
                raise ValidationError({'budget_destination': "Un projet de destination est obligatoire pour un transfert."})
            if self.budget == self.budget_destination:
                raise ValidationError({'budget_destination': "Le projet de destination doit être différent du projet d'origine."})
        elif self.budget_destination:
            # Si ce n'est pas un transfert mais qu'un projet a été sélectionné par erreur
            self.budget_destination = None

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        if self.type_transaction == 'TRANSFERT':
            return f"TRANSFERT: {self.budget.titre} → {self.budget_destination.titre} ({self.montant}€)"
        return f"{self.type_transaction} - {self.libelle} ({self.montant}€)"


    def get_absolute_url(self):
        return self.budget.get_absolute_url()

    def get_update_url(self):
        return reverse('compta:modifier_transaction', kwargs={'pk':self.pk})

    def get_delete_url(self):
        return reverse('compta:supprimer_transaction', kwargs={'pk':self.pk})


class DocumentType(models.TextChoices):
    DEVIS = 'DEVIS', 'Devis'
    FACTURE = 'FACTURE', 'Facture'

class DocumentStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Brouillon'
    SENT = 'SENT', 'Envoyé'
    ACCEPTED = 'ACCEPTED', 'Accepté'
    REJECTED = 'REJECTED', 'Refusé'
    PAID = 'PAID', 'Payé'



# Sur ton modèle Facture (ou un modèle générique Document) :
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
        return reverse('compta:client_update', kwargs={'pk':self.pk})

    def save(self, asso=None, *args, **kwargs):
        if not self.code_client:
            if asso:
                self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"CLI-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            # Utilisation d'une transaction atomique pour éviter deux reçus avec le même numéro
            with transaction.atomic():
                derniere = Client.objects.select_for_update().filter(asso=self.asso,
                    code_client__startswith=prefixe
                ).order_by('id').last()

                if derniere:
                    # Extraction du dernier numéro séquentiel
                    dernier_numero = int(derniere.code_client.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                # Formatage du numéro sur 5 chiffres (ex: 00001)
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
        return reverse('compta:product_update', kwargs={'pk':self.pk})

    def save(self, asso=None, *args, **kwargs):
        if not self.code_product:
            if asso:
                self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"P-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            # Utilisation d'une transaction atomique pour éviter deux reçus avec le même numéro
            with transaction.atomic():
                derniere = Product.objects.select_for_update().filter(asso=self.asso,
                    code_product__startswith=prefixe
                ).order_by('id').last()

                if derniere:
                    # Extraction du dernier numéro séquentiel
                    dernier_numero = int(derniere.code_product.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                # Formatage du numéro sur 5 chiffres (ex: 00001)
                self.code_product = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)


class AssoInfo(models.Model):
    name = models.CharField(max_length=255, verbose_name="Nom / Raison sociale")
    #abreviation = models.CharField(max_length=3, verbose_name="Abreviation (3 lettres sans espaces)")
    siret = models.CharField(max_length=20, verbose_name="SIRET")
    iban = models.CharField(max_length=38, verbose_name="IBAN")
    bic = models.CharField(max_length=11, verbose_name="BIC")
    is_default = models.BooleanField(default=False, verbose_name="Vendeur par défaut")
    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)
    adresse = models.TextField(max_length=255, null=True,)

    class Meta:
        verbose_name = "Vendeur"
        verbose_name_plural = "Vendeurs"
        constraints = [
            models.UniqueConstraint(fields=['asso', 'is_default'], name='unique defaut par Groupe')
        ]

    def __str__(self):
        return f"{self.name} ({self.siret})"

    def get_absolute_url(self):
        return reverse('compta:asso_info_update', kwargs={'pk':self.pk})

class Facture(models.Model):
    number = models.CharField(max_length=50, unique=True, verbose_name="Numéro de facture")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="factures", verbose_name="Client")
    created_at = models.DateField(auto_now_add=True, verbose_name="Date d'émission")
    date_echeance = models.DateField(verbose_name="Date d'échéance")

    # Informations du Vendeur (mémorisées par facture)
    # Association au modèle AssoInfo
    asso_info = models.ForeignKey(AssoInfo, on_delete=models.PROTECT, related_name="documents", verbose_name="AssoInfo", null=False, )
    projet = models.ForeignKey(Projet, on_delete=models.CASCADE, related_name='facture_emise', blank=True, null=True)

    document_type = models.CharField(max_length=10, choices=DocumentType.choices, default=DocumentType.FACTURE)
    status = models.CharField(max_length=10, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)
    is_archived = models.BooleanField(default=False)
    facture_link = models.CharField(max_length=100, blank=True)

    asso = models.ForeignKey(Asso, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "Facture"
        verbose_name_plural = "Factures"

    def __str__(self):
        return f"Facture {self.number} - {self.client.name}"

    def get_absolute_url(self):
        return reverse('compta:document_detail', kwargs={'pk':self.pk})

    def get_update_url(self):
        return reverse('compta:document_update', kwargs={'pk':self.pk})

    # @property
    # def get_document_typedisplay(self):
    #     return "tititit" #self.get_document_type_display

    @property
    def total_ht(self):
        return sum(item.total_ht for item in self.items.all())

    @property
    def total_ttc(self):
        # Franchise en base de TVA : HT == TTC
        return self.total_ht

    def save(self, asso_info=None, doc_type=None, *args, **kwargs):
        if not self.number and asso_info and doc_type:
            self.asso_info = asso_info
            self.asso = asso_info.asso
            self.document_type = doc_type
            pre_prefixe = "FA" if doc_type == DocumentType.FACTURE else "DEV"
            annee_en_cours = timezone.now().year
            prefixe = f"{pre_prefixe}-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            # Utilisation d'une transaction atomique pour éviter deux reçus avec le même numéro
            with transaction.atomic():
                derniere = Facture.objects.select_for_update().filter(asso=self.asso,
                    number__startswith=prefixe).order_by('id').last()

                if derniere:
                    # Extraction du dernier numéro séquentiel
                    dernier_numero = int(derniere.number.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                # Formatage du numéro sur 5 chiffres (ex: 00001)
                self.number = f"{prefixe}{nouveau_numero:05d}"

        super().save(*args, **kwargs)

class FactureItem(models.Model):
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, verbose_name="Produit")
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)], verbose_name="Quantité")
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Prix unitaire HT appliqué"
    )

    def __str__(self):
        return f"Facture {self.facture.number} - {self.product.name} - {self.quantity} - {self.total_ht} euros"

    class Meta:
        verbose_name = "Ligne de facture"
        verbose_name_plural = "Lignes de facture"

    def save(self, *args, **kwargs):
        # Utiliser automatiquement le prix actuel du produit si non spécifié
        if not self.unit_price:
            self.unit_price = float(self.product.unit_price)
        super().save(*args, **kwargs)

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
    numero_recu = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True, verbose_name="Description")

    def __str__(self):
        return f"Reçu n°{self.numero_recu} - {self.nom_donateur}"

    def get_absolute_url(self):
        return reverse('compta:recu_detail', kwargs={'pk':self.pk})

    def save(self, asso, *args, **kwargs):
        if not self.numero_recu:
            self.asso = asso
            annee_en_cours = timezone.now().year
            prefixe = f"RF-{slugify_pcat_mini(self.asso.nom[:5])}-{annee_en_cours}-"

            # Utilisation d'une transaction atomique pour éviter deux reçus avec le même numéro
            with transaction.atomic():
                dernier_recu = RecuFiscal.objects.select_for_update().filter(asso=self.asso,
                    numero_recu__startswith=prefixe
                ).order_by('id').last()

                if dernier_recu:
                    # Extraction du dernier numéro séquentiel
                    dernier_numero = int(dernier_recu.numero_recu.split('-')[-1])
                    nouveau_numero = dernier_numero + 1
                else:
                    nouveau_numero = 1

                # Formatage du numéro sur 5 chiffres (ex: 00001)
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
    doc = models.FileField(verbose_name='Facture Reçue', upload_to=facturerecue_get_upload_path, )
    montant = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = "Facture Reçue"
        verbose_name_plural = "Factures Reçues"

    def __str__(self):
        return f"Facture reçue {self.titre} - {self.identifiant}"

    def get_download_url(self):
        return reverse("compta:download_facturerecue", kwargs={"pk":self.pk})

    def get_update_url(self):
        return reverse('compta:facturerecue_update', kwargs={'pk':self.pk})