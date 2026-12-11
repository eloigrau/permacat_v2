from django.contrib import admin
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


# @admin.register(BudgetProjet)
# class BudgetProjet_Admin(admin.ModelAdmin):
#     list_display  = ('titre', 'projet',  'slug')
#     search_fields = ('titre',)
#
# @admin.register(Transaction)
# class Transaction_Admin(admin.ModelAdmin):
#     list_display  = ('libelle', 'budget', 'budget_destination', 'type_transaction', 'montant')
#     search_fields = ('libelle',)
#
# @admin.register(BudgetCercle)
# class BudgetCercle_Admin(admin.ModelAdmin):
#     list_display  = ('cercle', 'titre', 'slug',)
#     search_fields = ('titre',)
#
#
#
#
# @admin.register(Client)
# class ClientAdmin(admin.ModelAdmin):
#     list_display = ('asso', 'code_client', 'name', 'siret')
#     search_fields = ('code_client', 'name', 'siret')
#
#
# @admin.register(Product)
# class ProductAdmin(admin.ModelAdmin):
#     list_display = ('code_product', 'name', 'unit_price')
#     search_fields = ('code_product', 'name')
#
# @admin.register(AssoInfo)
# class AssoInfoAdmin(admin.ModelAdmin):
#     list_display = ('name', 'siret', 'bic', 'iban', 'adresse', 'is_default')
#     list_editable = ('is_default',)
#
# @admin.register(FactureItem)
# class FactureItemAdmin(admin.ModelAdmin):
#     model = FactureItem
#     fields = ('product', 'quantity', 'unit_price')
#
# class FactureItemInline(admin.TabularInline):
#     model = FactureItem
#     extra = 1
#     fields = ('product', 'quantity', 'unit_price')

# @admin.register(Facture)
# class FactureAdmin(admin.ModelAdmin):
#     list_display = ('asso', 'number', 'client', 'created_at', 'get_total_ht', "is_archived", "status")
#     search_fields = ('number', 'client__name')
#     inlines = [FactureItemInline]
#
#     def get_total_ht(self, obj):
#         return f"{obj.total_ht:.2f} €"
#     get_total_ht.short_description = "Total HT / TTC"
#
#
# @admin.register(RecuFiscal)
# class RecuAdmin(admin.ModelAdmin):
#     list_display = ('asso_info', 'nom_donateur', 'montant')
#     search_fields = ('montant', 'nom_donateur')
#
# @admin.register(FactureRecue)
# class FactureRecueAdmin(admin.ModelAdmin):
#     list_display = ('asso', 'identifiant', 'titre', 'date_echeance', 'montant', 'doc')
#     search_fields = ('montant','identifiant', 'titre', 'doc')


class ClassePCGFilter(admin.SimpleListFilter):
    """Filtre les comptes par première chiffre du code PCG (6, 7, 8, etc.)."""
    title = "Classe PCG"
    parameter_name = "classe_pcg"

    def lookups(self, request, model_admin):
        return [
            ("6", "Classe 6 — Charges"),
            ("7", "Classe 7 — Produits"),
            ("8", "Classe 8 — Comptes spéciaux"),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(code__startswith=self.value())
        return queryset

@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "simple_label",
        "label",
        "direction",
        "is_active",
    )
    list_display_links = ("code", "label")
    list_editable = ("simple_label", "direction", "is_active")
    list_filter = ("direction", "is_active", ClassePCGFilter)
    search_fields = ("code", "label", "simple_label", "help_text")
    ordering = ("code",)
    actions = ["activer_comptes", "desactiver_comptes"]

    @admin.action(description="Activer les comptes sélectionnés pour la saisie")
    def activer_comptes(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f"{updated} compte(s) activé(s).")

    @admin.action(description="Masquer les comptes sélectionnés de la saisie")
    def desactiver_comptes(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f"{updated} compte(s) masqué(s) de la saisie.")

class BudgetProjetInline(admin.TabularInline):
    model = BudgetProjet
    extra = 0
    fields = ("titre", "projet", "coef_km", "budget_global_projet", "budget_global_asso", "actif")
    show_change_link = True

@admin.register(BudgetCercle)
class BudgetCercleAdmin(admin.ModelAdmin):
    list_display = ("titre", "cercle", "slug")
    search_fields = ("titre", "cercle__titre", "description")
    prepopulated_fields = {"slug": ("titre",)}
    inlines = [BudgetProjetInline]

@admin.register(BudgetProjet)
class BudgetProjetAdmin(admin.ModelAdmin):
    list_display = (
        "titre",
        "projet",
        "budget_cercle",
        "coef_km",
        "budget_global_projet",
        "budget_global_asso",
        "actif",
    )
    list_filter = ("actif", "budget_global_projet", "budget_global_asso", "budget_cercle")
    search_fields = ("titre", "projet__titre", "budget_cercle__titre")
    prepopulated_fields = {"slug": ("titre",)}
    list_select_related = ("projet", "budget_cercle")

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = (
        "date",
        "type_transaction",
        "account",
        "libelle",
        "montant",
        "budget",
        "budget_destination",
    )
    list_filter = ("type_transaction", "account", "date", "budget__budget_cercle")
    search_fields = ("libelle", "description", "account__code", "account__label", "account__simple_label")
    date_hierarchy = "date"
    list_select_related = ("budget", "budget_destination", "account")
    autocomplete_fields = ("account",)

@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("code_client", "name", "siret", "email", "telephone", "asso")
    list_filter = ("asso",)
    search_fields = ("code_client", "name", "siret", "email")
    list_select_related = ("asso",)

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("code_product", "name", "unit_price", "account", "asso")
    list_filter = ("asso", "account")
    search_fields = ("code_product", "name", "description", "account__code")
    list_select_related = ("account", "asso")
    autocomplete_fields = ("account",)

@admin.register(AssoInfo)
class AssoInfoAdmin(admin.ModelAdmin):
    list_display = ("name", "siret", "iban", "bic", "is_default", "asso")
    list_filter = ("is_default", "asso")
    search_fields = ("name", "siret", "iban")
    list_select_related = ("asso",)


@admin.register(FactureItem)
class FactureItemAdmin(admin.ModelAdmin):
    model = FactureItem
    fields = ('product', 'quantity', 'unit_price', 'account')


class FactureItemInline(admin.TabularInline):
    model = FactureItem
    extra = 1
    fields = ("product", "account", "quantity", "unit_price")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "account":
            qs = Account.objects.filter(code__startswith="7").order_by("code")
            # Inclut aussi le compte déjà assigné à la ligne en cours d'édition, même s'il n'est pas en classe 7
            object_id = request.resolver_match.kwargs.get("object_id") if request.resolver_match else None
            if object_id:
                existing_ids = (
                    FactureItem.objects.filter(facture_id=object_id, account_id__isnull=False)
                    .values_list("account_id", flat=True)
                )
                qs = (qs | Account.objects.filter(pk__in=existing_ids)).distinct().order_by("code")
            kwargs["queryset"] = qs
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

@admin.register(Facture)
class FactureAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "document_type",
        "status",
        "client",
        "projet",
        "created_at",
        "date_echeance",
        "total_ttc_affichage",
        "is_archived",
    )
    list_filter = ("document_type", "status", "is_archived", "projet__asso", "date_echeance")
    search_fields = ("number", "client__name", "client__code_client", "projet__titre")
    date_hierarchy = "date_echeance"
    list_select_related = ("client", "projet", "asso_info", "asso")
    inlines = [FactureItemInline]

    @admin.display(description="Total TTC", ordering="id")
    def total_ttc_affichage(self, obj):
        return f"{obj.total_ttc:.2f} €"

@admin.register(RecuFiscal)
class RecuFiscalAdmin(admin.ModelAdmin):
    list_display = (
        "numero_recu",
        "date",
        "type_versement",
        "nom_donateur",
        "prenom_donateur",
        "montant",
        "account",
        "asso",
    )
    list_filter = ("type_versement", "account", "asso", "date")
    search_fields = ("numero_recu", "nom_donateur", "prenom_donateur", "account__code")
    date_hierarchy = "date"
    list_select_related = ("account", "asso", "asso_info")
    autocomplete_fields = ("account",)

@admin.register(FactureRecue)
class FactureRecueAdmin(admin.ModelAdmin):
    list_display = (
        "identifiant",
        "titre",
        "date_echeance",
        "montant",
        "statut",
        "account",
        "projet",
        "asso",
        "is_archived",
    )
    list_filter = ("statut", "account", "is_archived", "asso", "date_echeance")
    search_fields = ("identifiant", "titre", "account__code", "account__simple_label", "projet__titre")
    date_hierarchy = "date_echeance"
    list_select_related = ("account", "projet", "asso")
    autocomplete_fields = ("account",)
