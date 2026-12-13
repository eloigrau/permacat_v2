from .models import BudgetCercle, BudgetProjet, Transaction
from defraiement.models import NoteDeFrais, Reunion
from .forms import TransactionForm, BudgetProjetForm, TransationChangeForm, ClientForm, AssoInfoForm,\
    ProductForm
from django.contrib.auth.decorators import login_required
from blog.models import Projet
from django.http import Http404, FileResponse, HttpResponseForbidden
from django.shortcuts import HttpResponseRedirect
from .models import Client, Product, AssoInfo
from django.http import HttpResponse
from django.template.loader import render_to_string
from weasyprint import HTML
from bourseLibre.utils import testIsMembreAsso, testIsMembreAsso_bool, TestMembreAssoMixin, TestBureauAssoMixin, UserPassesTestMixin
from .models import RecuFiscal, FactureRecue
from bourseLibre.models import Asso
from django.db import IntegrityError
from .forms import RecuFiscalForm, FactureRecueForm, FactureRecueChangeForm, FactureForm, FactureItemFormSet, FactureStatutForm, FactureChangeForm
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.contrib import messages
from django.db import transaction, models
from .models import Facture, DocumentStatus, DocumentType, FactureItem
import csv

# -----------------------
@login_required
def tableau_de_bord(request):
    if not "asso_slug" in request.session:
        asso_slug = "public"
    else:
        asso_slug = request.session["asso_slug"]
    if not testIsMembreAsso_bool(request, asso_slug):
        return HttpResponseForbidden("Vous n'avez pas l'autorisation de supprimer")

    cercles = BudgetCercle.objects.filter(cercle__asso__slug=asso_slug).prefetch_related('budgetprojets__transactions').all()

    return render(request, 'compta/tableau_de_bord.html', {'cercles': cercles})


@login_required
def detail_budget(request, budget_id):
    budget = get_object_or_404(BudgetProjet, id=budget_id)
    if not testIsMembreAsso_bool(request, budget.projet.asso.slug):
        return HttpResponseForbidden("Désolé, vous n'avez pas l'autorisation ")

    request.session["asso_slug"] = budget.projet.asso.slug

    annee = request.GET.get('annee', None)

    # On récupère toutes les transactions liées au projet (débits, crédits, transferts sortants)
    if annee :
        transactions_importantes = budget.transactions.filter(date__year=annee)
    else:
        transactions_importantes = budget.transactions.all()

    # On récupère aussi les transferts d'argent arrivés sur ce projet
    if annee :
        transferts_recus = budget.transferts_recus.filter(date__year=annee)
    else:
        transferts_recus = budget.transferts_recus.all()

    factures_recues = budget.get_factures_recues(annee)
    facturesrecue_total = budget.get_total_factures_recues(annee)
    total_factures_recues_nonpayees = budget.get_total_factures_recues_nonpayees(annee)

    factures_emises = budget.get_factures_emises(annee)
    facturesemises_total = budget.get_total_factures_emises(annee)
    total_factures_emises_nonpayees = budget.get_total_factures_emises_nonpayees(annee)

    defraiements = budget.get_total_defraiements(annee)
    ndf = budget.get_total_ndf(annee)
    annees_disponibles = (
        Transaction.objects.annotate(annee=ExtractYear('date'))
        .values_list('annee', flat=True)
        .distinct()
        .order_by('-annee')
    )
    return render(request, 'compta/detail_budget.html', {
        'budget': budget,
        'annee':annee,
        'annees_disponibles':annees_disponibles,
        'transactions': transactions_importantes,
        'transferts_recus': transferts_recus,
        'factures_recues': factures_recues, 'facturesrecue_total':facturesrecue_total,
        "total_factures_recues_nonpayees":total_factures_recues_nonpayees,
        'factures_emises': factures_emises, 'facturesemises_total':facturesemises_total,
        "total_factures_emises_nonpayees":total_factures_emises_nonpayees,
        "defraiements":defraiements, "ndf":ndf
    })

@login_required
def ajouter_transaction(request, projet_id):
    budgetprojet = BudgetProjet.objects.get(id=projet_id)
    form = TransactionForm(budgetprojet, request.POST or None)

    if form.is_valid():
        transaction = form.save()
        return redirect('compta:detail_budget', budget_id=transaction.budget.id)
    return render(request, 'compta/ajouter_transaction.html', {'form': form, "budgetprojet":budgetprojet})



class ModifierTransaction(TestMembreAssoMixin, UpdateView):
    model = Transaction
    form_class = TransationChangeForm
    template_name_suffix = '_modifier'

    # fields = ['user','site_web','description', 'competences', 'adresse', 'avatar', 'inscrit_newsletter']

    #def get_object(self):
    #    return Transaction.objects.get(pk=self.kwargs['transaction_pk'])

    def form_valid(self, form):
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_form(self, *args, **kwargs):
        form = super(ModifierTransaction, self).get_form(*args, **kwargs)
        #form.fields["asso"].choices = [(x.id, x.nom) for x in Asso.objects.all().order_by("id") if
        #                               self.request.user.estMembre_str(x.slug)]
        #form.fields["cercle"].choices = [(x.id, '(' + x.asso.nom +') ' + x.titre) for x in Cercle.objects.all().order_by("id") if self.request.user.estMembre_str(x.asso.slug)]

        return form


class SupprimerTransaction(TestMembreAssoMixin, DeleteView): #DeleteAccess,
    model = Transaction
    template_name_suffix = '_supprimer'

    #    fields = ['user','site_web','description', 'competences', 'adresse', 'avatar', 'inscrit_newsletter']
    def form_valid(self, form):
        success_url = self.object.budget.get_absolute_url()
        self.object.delete()
        return HttpResponseRedirect(success_url)

@login_required
def ajouter_budgetProjet(request):

    if "projet_slug" in request.GET:
        projet = Projet.objects.get(slug=request.GET["projet_slug"])
        asso_slug = projet.asso.slug
    else:
        projet = None
        if "asso_slug" in request.session:
            asso_slug = request.session["asso_slug"]
        else:
            asso_slug = 'public'

    if not testIsMembreAsso_bool(request, asso_slug):
        return HttpResponseForbidden("Désolé, vous n'avez pas l'autorisation ")

    form = BudgetProjetForm(asso_slug, projet, request.POST or None)

    if form.is_valid():
        budget_projet = form.save()
        return redirect('compta:detail_budget', budget_id=budget_projet.id)

    return render(request, 'compta/ajouter_budget.html', {'form': form})


class BudgetProjetUpdateView(TestMembreAssoMixin, UpdateView):
    model = BudgetProjet
    form_class = BudgetProjetForm
    template_name = 'compta/modifier_budget.html'

    def get_form(self):
        return BudgetProjetForm(self.object.projet.asso.slug, self.object.projet, **self.get_form_kwargs())

    def form_valid(self, form):
        self.object = form.save()
        return redirect(self.object.get_absolute_url())

@login_required
def generate_facture_pdf(request, facture_id):
    facture = get_object_or_404(Facture, pk=facture_id)

    if not testIsMembreAsso_bool(request, facture.asso.slug):
        return HttpResponseForbidden("Désolé, vous n'avez pas l'autorisation ")

    context = {
        'facture': facture,
    }

    # Rendu du template HTML
    html_string = render_to_string('compta/facture_template_pdf.html', context)

    # Conversion en PDF via WeasyPrint
    pdf_file = HTML(string=html_string).write_pdf()

    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="Facture_{facture.number}.pdf"'
    return response


# -------------------------------------------------------------------
# LISTES & DÉTAILS (FACTURES & DEVIS)
# -------------------------------------------------------------------

class FactureListView(TestMembreAssoMixin, ListView):
    model = Facture
    template_name = 'compta/facture_list.html'
    context_object_name = 'factures'

    def get_queryset(self):
        # Filtre les factures non archivées
        return Facture.objects.filter(projet__asso=self.asso).order_by("-document_type", "-number")


class DevisListView(TestMembreAssoMixin, ListView):
    model = Facture
    template_name = 'compta/devis_list.html'
    context_object_name = 'deviss'

    def get_queryset(self):
        # Filtre les devis non archivés
        return Facture.objects.filter(projet__asso=self.asso, is_archived=False, document_type=DocumentType.DEVIS)


class ArchivedDocumentListView(TestMembreAssoMixin, ListView):
    model = Facture
    template_name = 'compta/archived_list.html'
    context_object_name = 'documents'

    def get_queryset(self):
        return Facture.objects.filter(projet__asso=self.asso, is_archived=True)


class DocumentDetailView(TestMembreAssoMixin, DetailView):
    model = Facture
    template_name = 'compta/document_detail.html'
    context_object_name = 'document'


# -------------------------------------------------------------------
# CRÉATION & ÉDITION
# -------------------------------------------------------------------
#
@login_required
def create_document(request, doc_type=DocumentType.FACTURE):
    """Vue générique pour créer une facture ou un devis avec ses lignes."""
    asso = testIsMembreAsso(request, request.session["asso_slug"])
    form = FactureForm(request.POST or None, asso_slug=asso.slug)
    formset = FactureItemFormSet(request.POST or None, asso_slug=asso.slug)

    if form.is_valid() and formset.is_valid():
        with transaction.atomic():
            asso = Asso.objects.get(slug=request.session["asso_slug"])
            asso_info, created = AssoInfo.objects.get_or_create(asso__slug=request.session["asso_slug"],
                                                                asso=asso,
                                                                is_default=True)
            if created:
                asso_info.name = asso.nom
                asso_info.save()
            document = form.save(asso_info, doc_type)

            formset.instance = document
            formset.save()

        messages.success(request, f"{'Facture' if doc_type == DocumentType.FACTURE else 'Devis'} créé(e) avec succès.")
        return redirect('compta:document_detail', pk=document.pk)

    return render(request, 'compta/document_form.html', {
        'form': form,
        'formset': formset,
        'doc_type': doc_type,
        'title': f"Créer un {'devis' if doc_type == DocumentType.DEVIS else 'facture'}"
    })

@login_required
def update_document(request, pk):
    """Vue pour éditer un devis ou une facture existante."""
    document = get_object_or_404(Facture, pk=pk)

    if document.is_archived:
        messages.error(request, "Un document archivé ne peut pas être modifié.")
        return redirect('compta:document_detail', pk=document.pk)

    form = FactureChangeForm(request.POST or None, instance=document)
    formset = FactureItemFormSet(request.POST or None, instance=document)

    if form.is_valid() and formset.is_valid():
        with transaction.atomic():
            asso = Asso.objects.get(slug=request.session["asso_slug"])
            asso_info, created = AssoInfo.objects.get_or_create(asso__slug=request.session["asso_slug"],
                                                                asso=asso,
                                                                is_default=True)
            form.save(asso_info, document.document_type)
            formset.save()
        messages.success(request, "Document mis à jour avec succès.")
        return redirect('compta:document_detail', pk=document.pk)

    return render(request, 'compta/document_form.html', {
        'form': form,
        'formset': formset,
        'document': document,
        'title': f"Éditer le document {document.number}"
    })


@login_required
def document_update_statut(request, pk):
    """Vue pour éditer un devis ou une facture existante."""
    document = get_object_or_404(Facture, pk=pk)

    form = FactureStatutForm(request.POST or None, instance=document)

    if form.is_valid() :
        form.save()
        messages.success(request, "Document mis à jour avec succès.")
        return redirect('compta:document_detail', pk=document.pk)

    return render(request, 'compta/document_statut_form.html', {
        'form': form,
        'document': document,
        'title': f"Changer le statut du document {document.number}"
    })
# -------------------------------------------------------------------
# ARCHIVAGE & ACTIONS
# -------------------------------------------------------------------

@login_required
def archive_document(request, pk):
    """Archive un document (soft delete)."""
    document = get_object_or_404(Facture, pk=pk)
    document.is_archived = True
    document.save(document.asso_info, document.document_type)
    messages.info(request, f"Le document {document.number} a été archivé.")
    return redirect('compta:archived_list')


def unarchive_document(request, pk):
    """Restaure un document archivé."""
    document = get_object_or_404(Facture, pk=pk)
    document.is_archived = False
    document.save()
    messages.success(request, f"Le document {document.number} a été restauré.")
    return redirect('compta:document_detail', pk=document.pk)


@login_required
def convert_devis_to_facture(request, pk):
    """Transforme un devis en facture."""
    devis = get_object_or_404(Facture, pk=pk, document_type=DocumentType.DEVIS)
    new_facture = Facture(client=devis.client, projet=devis.projet,
                          status=DocumentStatus.DRAFT, date_echeance=devis.date_echeance,
                          is_archived=True
                          )
    new_facture.save(asso_info=devis.asso_info, doc_type=DocumentType.FACTURE,)
    for p in devis.items.all():
        item = FactureItem.objects.create(facture=p.facture, product=p.product,quantity=p.quantity, unit_price=p.unit_price )
        new_facture.items.add(item)
    new_facture.save()
    devis.is_archived = True
    devis.facture_link = new_facture.get_absolute_url()
    devis.save()

    messages.success(request, f"Le devis a été converti en facture {devis.number} -> {new_facture.number} et archivé.")
    return redirect('compta:document_detail', pk=new_facture.pk)


@login_required
def dupliquer_document(request, pk):
    """Transforme un devis en facture."""
    devis = get_object_or_404(Facture, pk=pk)
    new_facture = Facture(client=devis.client, projet=devis.projet,
                          status=DocumentStatus.DRAFT, date_echeance=devis.date_echeance,
                          is_archived=False
                          )
    new_facture.save(asso_info=devis.asso_info, doc_type=devis.document_type)
    for p in devis.items.all():
        item = FactureItem.objects.create(facture=p.facture, product=p.product,quantity=p.quantity, unit_price=p.unit_price )
    new_facture.save()

    messages.success(request, f"Le <a href='"+ devis.get_absolute_url() + f"'>document {devis.number} </a> a été dupliqué {new_facture.number}</a>.")
    return redirect('compta:document_detail', pk=new_facture.pk)

# ==========================================
# VUES GESTION VENDEURS (ASSO)
# ==========================================

class AssoInfoListView(TestMembreAssoMixin, ListView):
    model = AssoInfo
    template_name = 'compta/asso_info_list.html'
    context_object_name = 'asso_infos'

    def get_queryset(self):
        return AssoInfo.objects.filter(asso=self.asso).order_by("asso__nom", "name")

class AssoInfoCreateView(TestMembreAssoMixin, CreateView):
    model = AssoInfo
    form_class = AssoInfoForm
    template_name = 'compta/asso_info_form.html'
    success_url = reverse_lazy('compta:asso_info_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Nouveau Vendeur"
        return context

    def form_valid(self, form):
        try:
            self.object = form.save()
            self.object.asso = self.asso
            self.object.save()
        except IntegrityError as e:
            messages.error(self.request, "Erreur : impossible de créer cet AssoInfo, peut etre qu'il existe deja une AssoInfo par defaut "
                                         "(enlever la par defaut, avant d'en ajouter une par defaut?")

        return HttpResponseRedirect(self.get_success_url())

class AssoInfoUpdateView(TestMembreAssoMixin, UpdateView):
    model = AssoInfo
    form_class = AssoInfoForm
    template_name = 'compta/asso_info_form.html'
    success_url = reverse_lazy('compta:asso_info_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Modifier le Vendeur"
        return context


    def form_valid(self, form):
        try:
            self.object = form.save()
        except IntegrityError as e:
            messages.error(self.request, "Erreur : impossible de créer cet AssoInfo, peut etre qu'il existe deja une AssoInfo par defaut "
                                         "(enlever la par defaut, avant d'en ajouter une par defaut?")

        return HttpResponseRedirect(self.get_success_url())


# ==========================================
# VUES GESTION PRODUITS (PRODUCT)
# ==========================================

class ProductListView(TestMembreAssoMixin, ListView):
    model = Product
    template_name = 'compta/product_list.html'
    context_object_name = 'products'

    def get_queryset(self):
        return Product.objects.filter(asso=self.asso).order_by("-code_product")


class ProductCreateView(TestMembreAssoMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = 'compta/product_form.html'
    success_url = reverse_lazy('compta:product_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Nouveau Produit"
        return context

    def form_valid(self, form):
        self.object = form.save(asso=self.asso)
        return HttpResponseRedirect(self.get_success_url())

class ProductUpdateView(TestMembreAssoMixin, UpdateView):
    model = Product
    form_class = ProductForm
    template_name = 'compta/product_form.html'
    success_url = reverse_lazy('compta:product_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Modifier le Produit"
        return context


# ==========================================
# VUES GESTION CLIENTS (CLIENT)
# ==========================================

class ClientListView(TestMembreAssoMixin, ListView):
    model = Client
    template_name = 'compta/client_list.html'
    context_object_name = 'clients'

    def get_queryset(self):
        return Client.objects.filter(asso=self.asso).order_by("-code_client")


class ClientCreateView(TestMembreAssoMixin, CreateView):
    model = Client
    form_class = ClientForm
    template_name = 'compta/client_form.html'
    success_url = reverse_lazy('compta:client_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Nouveau Client"
        return context


    def form_valid(self, form):
        self.object = form.save(asso=self.asso)
        return HttpResponseRedirect(self.get_success_url())

class ClientUpdateView(TestMembreAssoMixin, UpdateView):
    model = Client
    form_class = ClientForm
    template_name = 'compta/client_form.html'
    success_url = reverse_lazy('compta:client_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Modifier le Client"
        return context

    def form_valid(self, form):
        self.object = form.save(self.asso)
        return HttpResponseRedirect(self.get_success_url())

def accueil(request):
    return render(request, "compta/facturation_accueil.html")



# --- Liste des reçus ---
class RecuListView(TestMembreAssoMixin,ListView):
    model = RecuFiscal
    template_name = 'compta/recus/recu_list.html'
    context_object_name = 'recus'
    ordering = ['-date']
    paginate_by = 10


# --- Détail d'un reçu ---
class RecuDetailView(TestMembreAssoMixin,DetailView):
    model = RecuFiscal
    template_name = 'compta/recus/recu_detail.html'
    context_object_name = 'recu'


# --- Modification d'un reçu ---
class RecuUpdateView(TestMembreAssoMixin, UpdateView):
    model = RecuFiscal
    form_class = RecuFiscalForm
    template_name = 'compta/recus/recu_form.html'

    def get_success_url(self):
        return reverse_lazy('compta:recu_detail', kwargs={'pk': self.object.pk})


# --- Suppression d'un reçu ---
class RecuDeleteView(TestMembreAssoMixin,DeleteView):
    model = RecuFiscal
    template_name = 'compta/recus/recu_confirm_delete.html'
    success_url = reverse_lazy('compta:recu_list')


# --- Téléchargement PDF ---
@login_required
def telecharger_recu_pdf(request, pk):
    recu = get_object_or_404(RecuFiscal, pk=pk)
    html_string = render_to_string('compta/recus/recu_fiscal_pdf.html', {'recu': recu})
    pdf_file = HTML(string=html_string).write_pdf()

    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="recu_fiscal_{recu.numero_recu}.pdf"'
    return response

# --- Création d'un nouveau reçu ---
class RecuCreateView(TestMembreAssoMixin, CreateView):
    model = RecuFiscal
    form_class = RecuFiscalForm
    template_name = 'compta/recus/recu_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Nouveau reçu fiscal"
        context['button_text'] = "Créer le reçu"
        return context

    def get_success_url(self):
        return reverse_lazy('compta:recu_detail', kwargs={'pk': self.object.pk})

    def form_valid(self, form):
        self.object = form.save(asso=self.asso)
        return HttpResponseRedirect(self.get_success_url())



@login_required
def download_facturerecue(request, pk):
    document = get_object_or_404(FactureRecue, pk=pk)

    asso = testIsMembreAsso(request, document.asso.slug)

    # # --- NIVEAU 1 : FICHIER PUBLIC ---
    # if document.visibility == 'public':
    #     # Pas de vérification, tout le monde peut télécharger
    #     pass
    #
    # # --- NIVEAU 2 : UTILISATEURS CONNECTÉS ---
    # elif document.visibility == 'authenticated':
    #     if not request.user.is_authenticated:
    #         return HttpResponseForbidden("Vous devez être connecté pour accéder à ce fichier.")
    #
    # # --- NIVEAU 2 : UTILISATEURS CONNECTÉS ---
    # elif document.visibility == 'membre':
    #     if not document.asso.est_autorise(request.user):
    #         return HttpResponseForbidden("Vous devez être membre du groupe pour accéder à ce fichier.")
    #
    # # --- NIVEAU 3 : RESTREINT (Groupes / Utilisateurs / Propriétaire) ---
    # elif document.visibility == 'restricted':
    #     if not request.user.is_authenticated:
    #         return HttpResponseForbidden("Accès refusé. Veuillez vous connecter.")
    #
    #     # Un administrateur ou le propriétaire du fichier a toujours le droit
    #     is_owner = (document.uploaded_by == request.user)
    #     is_admin = request.user.is_staff or request.user.is_superuser
    #
    #     # Vérifie si l'utilisateur fait partie d'un groupe autorisé ou est explicitement autorisé
    #     user_in_groups = document.allowed_groups.filter(id__in=request.user.groups.all()).exists()
    #     user_explicitly_allowed = document.allowed_users.filter(id=request.user.id).exists()
    #
    #     if not (is_owner or is_admin or user_in_groups or user_explicitly_allowed):
    #         return HttpResponseForbidden("Vous n'avez pas les autorisations nécessaires pour accéder à ce fichier.")

    # --- SERVIR LE FICHIER ---
    if not document.doc:
        raise Http404("Fichier introuvable sur le serveur.")

    filename = document.doc.name.split('/')[-1]

    return FileResponse(document.doc.open('rb'), as_attachment=True, filename=filename)



class FactureRecueListView(TestMembreAssoMixin, ListView):
    model = FactureRecue
    template_name = 'compta/facturerecue_list.html'
    context_object_name = 'factures'

    def get_queryset(self):
        return FactureRecue.objects.filter(asso=self.asso).order_by("-date_echeance")


class FactureRecueCreateView(TestMembreAssoMixin, CreateView):
    model = FactureRecue
    form_class = FactureRecueForm
    template_name = 'compta/facturerecue_form.html'
    success_url = reverse_lazy('compta:facturerecue_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Nouvelle facture reçue"
        return context

    def form_valid(self, form):
        self.object = form.save(asso=self.asso)
        return HttpResponseRedirect(self.get_success_url())

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(FactureRecueCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['asso_slug'] = self.asso.slug
        return kwargs


class FactureRecueUpdateView(TestMembreAssoMixin, UpdateView):
    model = FactureRecue
    form_class = FactureRecueChangeForm
    template_name = 'compta/facturerecue_form.html'
    success_url = reverse_lazy('compta:facturerecue_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Modifier la facture reçue"
        return context


    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(FactureRecueUpdateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['asso_slug'] = self.asso.slug
        return kwargs


    def form_valid(self, form):
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


from datetime import date
from django.db.models import Sum, Q, F, ExpressionWrapper, DecimalField
from django.db.models.functions import ExtractYear
from django.shortcuts import render
from django.contrib.auth.decorators import login_required

@login_required
def operations_globales_par_annee(request, annee=None):
    if not "asso_slug" in request.session:
        return redirect("dashboard:choisirCollectif")

    asso = Asso.objects.get(slug=request.session["asso_slug"])
    if not testIsMembreAsso_bool(request, asso.slug):
        return HttpResponseForbidden("Désolé, vous n'avez pas l'autorisation ")


    # 1. Récupérer la liste de toutes les années ayant des opérations (ordre décroissant)
    annees_disponibles = (
        Transaction.objects.annotate(annee=ExtractYear('date'))
        .values_list('annee', flat=True)
        .distinct()
        .order_by('-annee')
    )

    # 2. Déterminer l'année à afficher
    if annee is None:
        annee = annees_disponibles[0] if annees_disponibles else date.today().year

    # 3. Récupérer toutes les opérations de l'année (tous cercles confondus)
    # select_related optimise la requête SQL en chargeant le cercle en même temps
    operations = (
        Transaction.objects.filter(budget__projet__asso=asso, date__year=annee)
        .select_related('budget')
        .order_by('budget', '-date')
    )

    budgets_cercles = BudgetCercle.objects.filter(cercle__asso=asso).prefetch_related('budgetprojets').order_by('cercle')

    totaux = {
        'total_recettes': sum([t.total_recettes(annee) for t in budgets_cercles]),
        'total_depenses': sum([t.total_depenses(annee) for t in budgets_cercles]),
        'total_global': sum([t.solde(annee) for t in budgets_cercles]),
        'total_operations': operations.aggregate(
            total_recettes=Sum('montant', filter=Q(type_transaction='RECETTE')),
            total_depenses=Sum('montant', filter=Q(type_transaction='DEPENSE')),
            total_solde=Sum('montant', filter=Q(type_transaction='RECETTE'))-Sum('montant', filter=Q(type_transaction='DEPENSE')),
            )
    }

    factures_emises = Facture.objects.exclude(Q(status='REJECTED')|Q(status='DRAFT')).filter(asso_info__asso=asso, date_echeance__year=annee, ).annotate(
            total=Sum(ExpressionWrapper(
            F('items__unit_price') * F('items__quantity'),
            output_field=DecimalField())),
    ).order_by('projet', '-date_echeance')
    factures_emises_total = sum([t.total for t in factures_emises])

    factures_recues = FactureRecue.objects.filter(asso=asso, date_echeance__year=annee).order_by('projet', '-date_echeance')
    factures_recues_total = sum([t.montant for t in factures_recues])

    ndf = NoteDeFrais.objects.filter(asso=asso, date_note__year=annee).annotate(
            total=Sum('montant'),
    ).order_by('projet', '-date_note')
    ndf_total = sum([float(t.total) for t in ndf if t.montant])
    defraiement = Reunion.objects.filter(asso=asso, start_time__year=annee).order_by('projet', '-start_time')
    defraiements_total = sum([t.get_total_frais_km() for t in defraiement])

    budgets_projets = BudgetProjet.objects.filter(projet__asso=asso).order_by('projet')

    #defraiements_budgets = [b.get_defraiements() for b in budgets_cercles]
    defraiements_projets = [(b.get_defraiements(annee), b.coef_km, b.titre) for b in budgets_projets]
    ndf_budgets = [b.get_ndf(annee) for b in budgets_projets]
    defraiements_budgets_total = sum([b.total_defraiement(annee) for b in budgets_cercles])

    context = {
        'annee_selectionnee': annee,
        'annees_disponibles': annees_disponibles,
        'operations': operations,
        'budgets_cercles':budgets_cercles,
        'totaux':totaux,
        'factures_emises':factures_emises,
        'factures_emises_total':factures_emises_total,
        'factures_recues':factures_recues,
        'factures_recues_total':factures_recues_total,
        'ndf':ndf,
        'ndf_budgets':ndf_budgets,
        'ndf_total':ndf_total,
        'defraiement':defraiement,
        'defraiements_total':defraiements_total,
        #'defraiements_budgets':defraiements_budgets,
        'defraiements_projets':defraiements_projets,
        'defraiements_budgets_total':defraiements_budgets_total
    }
    return render(request, 'compta/detail_operations.html', context)


@login_required
def bilan_global_view(request, budget_cercle_id):
    budget_cercle = get_object_or_404(BudgetCercle, pk=budget_cercle_id)

    if not "asso_slug" in request.session:
        return redirect("dashboard:choisirCollectif")

    asso = Asso.objects.get(slug=request.session["asso_slug"])
    if not testIsMembreAsso_bool(request, asso.slug):
        return HttpResponseForbidden("Désolé, vous n'avez pas l'autorisation ")

    # Récupération optionnelle de l'année (?annee=2026)
    annee_param = request.GET.get("annee")
    annee = int(annee_param) if annee_param and annee_param.isdigit() else None

    bilan = budget_cercle.get_bilan_global(annee=annee)

    # Listes filtrées pour l'affichage tabulaire dans le template
    lignes_produits = [
        ligne for ligne in bilan["par_compte"].values()
        if ligne["nature"] == "PRODUIT" and ligne["total_general"] != 0
    ]
    lignes_charges = [
        ligne for ligne in bilan["par_compte"].values()
        if ligne["nature"] == "CHARGE" and ligne["total_general"] != 0
    ]
    lignes_contributions = [
        ligne for ligne in bilan["par_compte"].values()
        if ligne["nature"] in ("CONTRIBUTION_PRODUIT", "CONTRIBUTION_CHARGE") and ligne["total_general"] != 0
    ]
    lignes_autres = [
        ligne for ligne in bilan["par_compte"].values()
        if ligne["nature"] == "AUTRE" and ligne["total_general"] != 0
    ]

    # Liste des années disponibles pour le sélecteur
    annees_disponibles = sorted(
        {
            d.year for d in budget_cercle.budgetprojets.values_list("transactions__date", flat=True) if d
        }
        | {
            d.year for d in budget_cercle.budgetprojets.values_list("projet__facture_recue__date_echeance", flat=True) if d
        },
        reverse=True,
    )

    context = {
        "budget_cercle": budget_cercle,
        "annee": annee,
        "annees_disponibles": annees_disponibles,
        "bilan": bilan,
        "totaux": bilan["totaux"],
        "lignes_produits": lignes_produits,
        "lignes_charges": lignes_charges,
        "lignes_contributions": lignes_contributions,
        "lignes_autres": lignes_autres,
        "par_budget_projet": bilan["par_budget_projet"],
    }
    return render(request, "compta/bilan_global.html", context)


from .models import BilanTousCercles



def _parse_annee(request):
    annee_raw = request.GET.get("annee")
    if annee_raw and annee_raw.isdigit():
        return int(annee_raw)
    return None


def bilan_tous_cercles_view(request):
    annee_raw = request.GET.get("annee")
    annee = int(annee_raw) if annee_raw and annee_raw.isdigit() else None

    bilan = BilanTousCercles(annee=annee).get_bilan()
    context = {
        "annee": bilan["annee"],
        "nb_cercles": bilan["nb_cercles"],
        "par_cercle": bilan["par_cercle"],
        "par_compte": bilan["par_compte"].values(),
        "totaux": bilan["totaux"],
    }
    return render(request, "compta/bilan_tous_cercles.html", context)


def export_bilan_tous_cercles_csv(request):
    """Exporte en CSV le bilan global de tous les cercles : section Par cercle puis Par compte PCG."""
    annee = _parse_annee(request)
    bilan = BilanTousCercles(annee=annee).get_bilan()

    suffixe_annee = f"_{annee}" if annee else "_toutes_annees"
    filename = f"bilan_tous_cercles{suffixe_annee}.csv"

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    # BOM UTF-8 pour une ouverture directe propre dans Excel
    response.write("\ufeff")

    writer = csv.writer(response, delimiter=";", lineterminator="\n")

    # En-tête général
    writer.writerow(["BILAN GLOBAL - TOUS LES CERCLES"])
    writer.writerow(["Exercice", annee if annee else "Toutes années"])
    writer.writerow(["Nombre de cercles", bilan["nb_cercles"]])
    writer.writerow(["Total Recettes (Classe 7)", f"{bilan['totaux']['total_recettes']:.2f}"])
    writer.writerow(["Total Dépenses (Classe 6)", f"{bilan['totaux']['total_depenses']:.2f}"])
    writer.writerow(["Résultat net", f"{bilan['totaux']['resultat_net']:.2f}"])
    writer.writerow(["Contributions volontaires 86", f"{bilan['totaux']['contributions_volontaires_86']:.2f}"])
    writer.writerow(["Contributions volontaires 87", f"{bilan['totaux']['contributions_volontaires_87']:.2f}"])
    writer.writerow(["Non ventilé", f"{bilan['totaux']['non_ventile']:.2f}"])
    writer.writerow([])

    # Section 1 : Détail par cercle
    writer.writerow(["DETAIL PAR CERCLE"])
    writer.writerow([
        "Budget Cercle",
        "Cercle",
        "Recettes",
        "Factures émises",
        "Dépenses",
        "Factures reçues",
        "Solde",
        "Transferts émis",
        "Transferts reçus",
        "Recettes non payées",
        "Dépenses non payées",
    ])
    for item in bilan["par_cercle"]:
        t = item["totaux"]
        writer.writerow([
            item["budget_cercle"].titre,
            str(item["cercle"]) if item["cercle"] else "",
            f"{t['total_recettes']:.2f}",
            f"{t['factures_emises']:.2f}",
            f"{t['total_depenses']:.2f}",
            f"{t['factures_recues']:.2f}",
            f"{t['resultat_net']:.2f}",
            f"{t['transferts_emis']:.2f}",
            f"{t['transferts_recus']:.2f}",
            f"{t['recettes_nonpayees']:.2f}",
            f"{t['depenses_nonpayees']:.2f}",
        ])
    writer.writerow([])

    # Section 2 : Consolidation par compte PCG
    writer.writerow(["CONSOLIDATION PAR COMPTE PCG"])
    writer.writerow([
        "Code PCG",
        "Libellé simplifié",
        "Libellé officiel PCG",
        "Nature",
        "Transactions",
        "Factures reçues",
        "Factures émises",
        "Notes de frais",
        "Défraiements km",
        "Reçus fiscaux",
        "Total général",
    ])

    for ligne in bilan["par_compte"].values():
        writer.writerow([
            ligne["code"],
            ligne["simple_label"],
            ligne["label"],
            ligne["nature"],
            f"{ligne['total_transactions']:.2f}",
            f"{ligne['total_factures_recues']:.2f}",
            f"{ligne['total_factures_emises']:.2f}",
            f"{ligne['total_ndf']:.2f}",
            f"{ligne['total_defraiements']:.2f}",
            f"{ligne['total_recus_fiscaux']:.2f}",
            f"{ligne['total_general']:.2f}",
        ])

    return response