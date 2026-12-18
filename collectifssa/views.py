from django.shortcuts import render
from django.http import HttpResponseForbidden
from .forms import ContactForm, InscriptionForm, CovoitForm, CommMessage_form, CommCLA_form
from .models import InscriptionCLA, Message_collectifssa, Covoit
from bourseLibre.forms import CaptchaForm
from bourseLibre.models import Profil
from actstream import action
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.views.generic import UpdateView


# Create your views here.
def accueil(request):
    msg = None
    msg2 = None
    msg3 = None
    anchor = None
    if request.user.is_anonymous:
        form_captcha = CaptchaForm(request.POST or None, )
        form_captcha2 = CaptchaForm(request.POST or None, )
        form_contact = ContactForm(request.POST or None)
        form_inscriptionCLA = InscriptionForm(request.POST or None)
    else:
        form_captcha = None
        form_captcha2 = None
        form_contact = ContactForm(request.POST or None, initial={"nom":request.user.username, "email":request.user.email, })
        form_inscriptionCLA = InscriptionForm(request.POST or None, initial={"nom":request.user.username, "email":request.user.email, })


    if request.method == 'POST':
        if form_contact.is_valid() and (not request.user.is_anonymous or form_captcha.is_valid()):
            anchor = "contact"
            try:
                if request.user.is_anonymous:
                    admin = Profil.objects.get(username="Eloi")
                    action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                        description="a envoyé un message au collectif SSA (anonyme)" )
                else:
                    action.send(request.user, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                        description="a envoyé un message au collectif SSA")
            except :
                pass
            form_contact.save()
            msg2 = "Votre message a bien été envoyé, merci !"
        elif form_contact.errors:
            msg2 = "<em>Une erreur s'est produite lors de l'envoi du message (%s), veuillez réessayer ou envoyer un mail à CollectifSSA66@proton.me </em>"%form_contact.errors

        # if form_inscriptionCLA.is_valid():
        #     try:
        #         if request.user.is_anonymous:
        #             admin = Profil.objects.get(username="Eloi")
        #             action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
        #                 description="inscription Mail CLA (anonyme) " + form_inscriptionCLA.cleaned_data["email"] )
        #         else:
        #             action.send(request.user, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
        #                 description="inscription Mail CLA")
        #         form_inscriptionCLA.save(type_atelier)
        #         msg3 = "Votre inscription a bien été enregistrée, merci !"
        #     except :
        #         pass

    return render(request, 'collectifssa/index.html', {"msg":msg, "msg2":msg2, "msg3":msg3, "form": form_contact, "form_captcha": form_captcha, "form_inscriptionCLA": form_inscriptionCLA, "form_captcha2": form_captcha2, "anchor":anchor })
#index #left-sidebar


def inscriptionCLA(request):
    msg = None
    if request.user.is_anonymous:
        form_captcha = CaptchaForm(request.POST or None, )
        form_inscriptionCLA = InscriptionForm(request.POST or None)
    else:
        form_captcha = None
        form_inscriptionCLA = InscriptionForm(request.POST or None, initial={"nom":request.user.username, "email":request.user.email, })

        if InscriptionCLA.objects.filter(nom=request.user.username, email=request.user.email).exists():
            return render(request, 'collectifssa/inscriptionCLA.html', {"deja_inscrit":1,"msg":msg, "form_captcha": form_captcha, "form_inscriptionCLA": form_inscriptionCLA })

    if form_inscriptionCLA.is_valid():
        form_inscriptionCLA.save()
        try:
            admin = Profil.objects.get(username="Eloi")
            if request.user.is_anonymous:
                action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                    description="inscription Mail CLA (anonyme) " + form_inscriptionCLA.cleaned_data["email"] )
            else:
                action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                    description="inscription Mail CLA")
        except :
            pass
        msg = "Votre inscription a bien été enregistré-e, merci !"
        return render(request, 'collectifssa/inscriptionCLA.html', {"deja_inscrit":2, "msg":msg, "form_captcha": form_captcha, "form_inscriptionCLA": form_inscriptionCLA })


    return render(request, 'collectifssa/inscriptionCLA.html', {"deja_inscrit":0, "msg":msg, "form_captcha": form_captcha, "form_inscriptionCLA": form_inscriptionCLA })



def inscription_atelier(request, type_atelier):
    msg = None

    if type_atelier != 'formation_1' and type_atelier != 'formation_2':
        return HttpResponseForbidden("Cet atelier n'existe pas, désolé !")

    if request.user.is_anonymous:
        form_captcha = CaptchaForm(request.POST or None, )
        form_inscription = InscriptionForm(request.POST or None)
    else:
        form_captcha = None
        form_inscription = InscriptionForm(request.POST or None, initial={"nom":request.user.username, "email":request.user.email, })

        if InscriptionCLA.objects.filter(nom=request.user.username, email=request.user.email, type_atelier=type_atelier).exists():
            return render(request, f'collectifssa/inscription_{type_atelier}.html', {"deja_inscrit":1,"msg":msg, "form_captcha": form_captcha, "form_inscription": form_inscription })

    if form_inscription.is_valid():
        form_inscription.save(type_atelier)
        try:
            admin = Profil.objects.get(username="Eloi")
            if request.user.is_anonymous:
                action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                    description=f"inscription Mail Atelier {type_atelier} (anonyme) " + form_inscription.cleaned_data["email"] )
            else:
                action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
                    description=f"inscription Mail {type_atelier}")
        except :
            pass
        msg = "Votre inscription a bien été enregistré-e, merci !"
        return render(request, f'collectifssa/inscription_{type_atelier}.html', {"deja_inscrit":2, "msg":msg, "form_captcha": form_captcha, "form_inscription": form_inscription })


    return render(request, f'collectifssa/inscription_{type_atelier}.html', {"deja_inscrit":0, "msg":msg, "form_captcha": form_captcha, "form_inscription": form_inscription })


def inscriptionCovoitCLA(request):
    msg = None
    deja_inscrit = 0
    if request.user.is_anonymous:
        form_captcha = CaptchaForm(request.POST or None, )
        form_covoit = CovoitForm(request.POST or None)
    else:
        form_captcha = None
        form_covoit = CovoitForm(request.POST or None, initial={"nom":request.user.username })


    if form_covoit.is_valid():
        form_covoit.save()
        admin = Profil.objects.get(username="Eloi")
        action.send(admin, verb='envoi_salon_prive',  url="/gestion/collectifssa/message_collectifssa/",
            description="inscription Covoit CLA " + form_covoit.cleaned_data["nom"] )
        deja_inscrit = 1

        return render(request, 'collectifssa/covoitCLA.html', {"deja_inscrit":deja_inscrit, "msg":msg, "form_captcha": form_captcha, "form": form_covoit })


    return render(request, 'collectifssa/covoitCLA.html', {"deja_inscrit":deja_inscrit, "msg":msg, "form_captcha": form_captcha, "form": form_covoit })

@login_required
def voirMessages_old(request):
    if not request.user.adherent_ssa:
        return HttpResponseForbidden()

    listeMessages = Message_collectifssa.objects.filter().order_by('-date', "nom")
    listeInscriptions = InscriptionCLA.objects.filter().order_by('-date', "nom")
    listeCovoit = Covoit.objects.filter().order_by('-date', "nom")

    return render(request, 'collectifssa/voir_inscriptions.html', {"listeMessages":listeMessages, "listeInscriptions":listeInscriptions, "listeCovoit":listeCovoit})

@login_required
def voirMessages(request):
    if not request.user.adherent_ssa:
        return HttpResponseForbidden()

    listeMessages = Message_collectifssa.objects.all().order_by('-date', "nom")
    listeInscriptions = InscriptionCLA.objects.all().order_by('-date', "nom")
    listeCovoit = Covoit.objects.all().order_by('-date', "nom")

    # Récupération du filtre GET
    type_atelier_filtre = (request.GET.get('type_atelier') or '').strip()
    if type_atelier_filtre:
        listeInscriptions = listeInscriptions.filter(type_atelier=type_atelier_filtre)

    # Liste des choix directement depuis le modèle InscriptionCLA
    type_atelier_field = InscriptionCLA._meta.get_field('type_atelier')
    choix_type_atelier = list(type_atelier_field.choices)

    # Onglet actif : ouvre automatiquement "inscriptions" si un filtre est présent
    active_tab = request.GET.get('tab') or ('inscriptions' if 'type_atelier' in request.GET else 'msg')

    return render(
        request,
        'collectifssa/voir_inscriptions.html',
        {
            "listeMessages": listeMessages,
            "listeInscriptions": listeInscriptions,
            "listeCovoit": listeCovoit,
            "choix_type_atelier": choix_type_atelier,
            "type_atelier_filtre": type_atelier_filtre,
            "active_tab": active_tab,
        },
    )

class CommentaireMessage_modifier(UpdateView, ):
    model = Message_collectifssa
    form_class = CommMessage_form
    template_name = 'collectifssa/modifCommentaire_msg.html'

    def get_initial(self):
        msg = Message_collectifssa.objects.get(pk=self.kwargs["pk"])
        return {
            'commentaire': msg.commentaire,
        }


class CommentaireCLA_modifier(UpdateView, ):
    model = InscriptionCLA
    form_class = CommCLA_form
    template_name = 'collectifssa/modifCommentaire_cla.html'

    def get_initial(self):
        msg = InscriptionCLA.objects.get(pk=self.kwargs["pk"])
        return {
            'commentaire': msg.commentaire,
        }




