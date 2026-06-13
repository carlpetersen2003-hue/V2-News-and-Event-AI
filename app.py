import streamlit as st
import feedparser
import requests
import re
import html
from bs4 import BeautifulSoup
from mistralai import Mistral
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

st.set_page_config(page_title="Think Tanks Monitor", layout="wide", page_icon="🔭")

# ==============================
# CONFIGURATION MISTRAL
# ==============================

MAX_CHARS = 12000
MISTRAL_MODEL = "mistral-small-latest"
NOTEBOOKLM_URL = "https://notebooklm.google.com/notebook/6c5a02cc-b53e-4247-895d-501b4b938951?addSource=true"
RSS_CACHE_TTL_SECONDS = 300


@st.cache_resource(show_spinner=False)
def creer_client_mistral(api_key):
    return Mistral(api_key=api_key)


def obtenir_client_mistral():
    try:
        api_key = st.secrets.get("MISTRAL_API_KEY")
    except Exception:
        api_key = None

    if not api_key:
        return None

    return creer_client_mistral(api_key)


# ==============================
# FONCTION : EXTRACTION ARTICLE COMPLET
# ==============================

@st.cache_data(show_spinner=False)
def extraire_texte_article(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for tag in soup(["script", "style", "header", "footer", "nav", "aside"]):
            tag.decompose()
        paragraphs = soup.find_all("p")
        texte = "\n".join(p.get_text() for p in paragraphs)
        texte = re.sub(r'\s+', ' ', texte)
        return texte.strip()
    except Exception:
        return ""


@st.cache_data(ttl=RSS_CACHE_TTL_SECONDS, show_spinner=False)
def charger_flux(url):
    try:
        flux = feedparser.parse(url)
        if flux.get("bozo_exception"):
            flux["bozo_exception"] = str(flux["bozo_exception"])
        return flux
    except Exception as exc:
        return feedparser.FeedParserDict({
            "entries": [],
            "feed": {},
            "bozo": True,
            "bozo_exception": str(exc),
        })


def nettoyer_html(raw_html):
    cleanr = re.compile('<.*?>')
    return re.sub(cleanr, '', raw_html)


def tronquer(texte, longueur):
    if len(texte) <= longueur:
        return texte
    return texte[:longueur].rstrip() + "..."


def lien_http_securise(url):
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        return html.escape(url, quote=True)
    return "#"


# ==============================
# FONCTION : PARSING DATE
# ==============================

def normaliser_datetime(dt):
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def parser_date(entry):
    """Extrait et formate la date d'une entrée RSS."""
    for attr in ['published_parsed', 'updated_parsed', 'created_parsed']:
        t = getattr(entry, attr, None)
        if t:
            try:
                return normaliser_datetime(datetime(*t[:6]))
            except Exception:
                pass
    # Fallback : lire la date brute
    for attr in ['published', 'updated']:
        raw = entry.get(attr, '')
        if raw:
            try:
                return normaliser_datetime(parsedate_to_datetime(raw))
            except Exception:
                pass
            try:
                return normaliser_datetime(datetime.fromisoformat(raw.replace("Z", "+00:00")))
            except Exception:
                pass
    return None


def formater_date(dt):
    if dt:
        return dt.strftime("%d %B %Y")
    return "Date inconnue"


# ==============================
# FONCTION : DETECTION EVENEMENT
# ==============================

MOTS_CLES_EVENEMENT = [
    "conférence", "conference", "colloque", "séminaire", "seminar",
    "webinaire", "webinar", "forum", "événement", "event", "rencontre",
    "débat", "table ronde", "roundtable", "workshop", "atelier",
    "lancement", "inauguration", "petit-déjeuner", "déjeuner-débat",
    "soirée", "journée d'études", "symposium"
]

def est_evenement(entry):
    """Détermine si une entrée RSS est un événement."""
    # Certains flux ont une catégorie explicite
    tags = entry.get('tags', [])
    for tag in tags:
        label = tag.get('term', '').lower() + tag.get('label', '').lower()
        if any(m in label for m in ['event', 'événement', 'agenda', 'conférence', 'colloque']):
            return True

    # Détection par mots-clés dans le titre ou le résumé
    texte = (entry.get('title', '') + ' ' + entry.get('summary', '')).lower()
    return any(mot in texte for mot in MOTS_CLES_EVENEMENT)


# ==============================
# FONCTION : GENERATION RESUME
# ==============================

def generer_resume(texte):
    try:
        client = obtenir_client_mistral()
        if client is None:
            return "Clé MISTRAL_API_KEY manquante : ajoutez-la dans les secrets Streamlit pour activer les résumés IA."

        if not texte.strip():
            return "Aucun texte exploitable n'a été trouvé pour générer un résumé."

        texte_utilise = texte[:MAX_CHARS]
        response = client.chat.complete(
            model=MISTRAL_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": f"""
Fais un résumé de l'article suivant en 5 points majeurs.

Le résumé commencera par une problématique générale formulée sous forme de question paradoxale.

Ensuite :
- 5 points différenciés par des emojis adaptés
- Chaque point contient, au format bullet point :
    • un titre court
    • une explication synthétique
    • si présent dans l'article : un chiffre ou exemple précis

Article :
{texte_utilise}
"""
                }
            ]
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"Erreur Mistral : {str(e)}"


# ==============================
# CONFIGURATION DES FLUX
# ==============================

# Flux publications
PUBLICATIONS_FEEDS = {
    "🧠 La Vie des Idées": "https://laviedesidees.fr/spip.php?page=backend",
    "🌍 Diploweb": "https://www.diploweb.com/spip.php?page=backend",
    "📚 Telos": "https://www.telos-eu.com/fr/rss.xml",
    "📰 Institut Montaigne": "https://www.institutmontaigne.org/rss.xml",
    "👁 Les Yeux du Monde": "https://les-yeux-du-monde.fr/feed",
}

# Flux événements — certains think tanks ont un flux agenda séparé
# Pour les autres, on filtre les événements depuis le flux principal
EVENEMENTS_FEEDS = {
    "🏛️ Sciences Po CERI": {
        "url": "https://www.sciencespo.fr/ceri/fr/rss.xml",
        "type": "filter"   # on filtre les événements depuis le flux général
    },
    "🇪🇺 Notre Europe – Institut Delors": {
        "url": "https://www.delorsinstitute.eu/feed/",
        "type": "filter"
    },
    "🔬 IFRI": {
        "url": "https://www.ifri.org/fr/rss.xml",
        "type": "filter"
    },
    "🌐 Bruegel": {
        "url": "https://www.bruegel.org/rss.xml",
        "type": "filter"
    },
    "📊 Terra Nova": {
        "url": "https://tnova.fr/feed/",
        "type": "filter"
    },
    "🔭 Fondation Jean Jaurès": {
        "url": "https://www.jean-jaures.org/feed/",
        "type": "filter"
    },
    "🏦 Institut Montaigne (Événements)": {
        "url": "https://www.institutmontaigne.org/rss.xml",
        "type": "filter"
    },
}


# ==============================
# INTERFACE STREAMLIT
# ==============================

st.markdown("""
<style>
    .event-card {
        background: #f8f9fa;
        border-left: 4px solid #1a73e8;
        padding: 12px 16px;
        margin-bottom: 12px;
        border-radius: 0 8px 8px 0;
    }
    .event-date {
        font-size: 0.85em;
        font-weight: 700;
        color: #1a73e8;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .event-title {
        font-size: 1.05em;
        font-weight: 600;
        margin: 4px 0;
    }
    .event-source {
        font-size: 0.85em;
        color: #666;
        font-style: italic;
    }
    .event-desc {
        font-size: 0.9em;
        color: #444;
        margin-top: 6px;
    }
    .section-divider {
        border: none;
        border-top: 2px solid #e0e0e0;
        margin: 30px 0;
    }
</style>
""", unsafe_allow_html=True)

st.title("🔭 Think Tanks Monitor")
st.caption("Veille automatisée sur les publications et événements des principaux think tanks")

# ==============================
# ONGLETS PRINCIPAUX
# ==============================

tab_publi, tab_events = st.tabs(["📚 Publications", "📅 Événements"])


# ==============================
# ONGLET PUBLICATIONS
# ==============================

with tab_publi:

    st.subheader("Dernières publications")

    for nom_flux, url_flux in PUBLICATIONS_FEEDS.items():

        st.header(nom_flux)
        flux = charger_flux(url_flux)
        entries = flux.get("entries", [])

        if not entries:
            st.error(f"Flux vide ou invalide pour {nom_flux}")
            continue

        key_affichage = f"show_all_{nom_flux}"
        if key_affichage not in st.session_state:
            st.session_state[key_affichage] = False

        articles_a_afficher = entries if st.session_state[key_affichage] else entries[:5]

        for article in articles_a_afficher:

            titre_article = article.get('title', 'Sans titre')
            lien_article = article.get('link', '#')

            with st.expander(f"📌 {titre_article}"):

                st.write(f"**Auteur** : {article.get('author', 'Inconnu')}")
                st.write(f"**Source** : {flux.get('feed', {}).get('title', nom_flux)}")

                texte_complet = extraire_texte_article(lien_article)
                if len(texte_complet) < 800:
                    texte_complet = nettoyer_html(article.get('summary', ''))

                st.write(f"**Aperçu :** {tronquer(texte_complet, 500)}")

                key_resume = f"resume_{nom_flux}_{lien_article}"
                if key_resume not in st.session_state:
                    st.session_state[key_resume] = None

                if st.button("✨ Résumé IA", key=f"btn_{key_resume}"):
                    with st.spinner("Analyse en cours..."):
                        resume = generer_resume(texte_complet)
                        st.session_state[key_resume] = resume

                if st.session_state[key_resume]:
                    st.info(st.session_state[key_resume])

                st.markdown(f"🧐 [Lire l'article complet]({lien_article})")

                if st.button("💬 Poser des questions à l'article", key=f"ask_{key_resume}"):
                    st.session_state[f"notebook_{key_resume}"] = True

                if st.session_state.get(f"notebook_{key_resume}", False):
                    st.text_area(
                        "Texte prêt à être copié dans NotebookLM :",
                        texte_complet,
                        height=300,
                        key=f"text_{key_resume}",
                    )
                    st.link_button(
                        "Ouvrir NotebookLM",
                        NOTEBOOKLM_URL
                    )

        if not st.session_state[key_affichage] and len(entries) > 5:
            if st.button("⬇️ Afficher plus", key=f"more_{nom_flux}"):
                st.session_state[key_affichage] = True
                st.rerun()
        elif st.session_state[key_affichage]:
            if st.button("⬆️ Réduire", key=f"less_{nom_flux}"):
                st.session_state[key_affichage] = False
                st.rerun()


# ==============================
# ONGLET ÉVÉNEMENTS
# ==============================

with tab_events:

    st.subheader("Prochains événements & agendas")
    st.caption("Conférences, colloques, séminaires, webinaires détectés dans les flux RSS")

    # Collecte tous les événements de tous les flux
    tous_evenements = []

    for nom_source, config in EVENEMENTS_FEEDS.items():
        with st.spinner(f"Chargement {nom_source}..."):
            flux = charger_flux(config["url"])
            entries = flux.get("entries", [])

        if not entries:
            continue

        for entry in entries:
            est_evt = est_evenement(entry)
            if not est_evt:
                continue

            dt = parser_date(entry)
            description = nettoyer_html(entry.get('summary', '')).strip()
            description = re.sub(r'\s+', ' ', description)[:400]

            tous_evenements.append({
                "date": dt,
                "titre": entry.get('title', 'Sans titre'),
                "source": nom_source,
                "lien": entry.get('link', '#'),
                "description": description,
            })

    # Tri par date (les plus proches en premier, None à la fin)
    def sort_key(e):
        if e["date"] is None:
            return datetime(9999, 12, 31)
        return e["date"]

    tous_evenements.sort(key=sort_key)

    if not tous_evenements:
        st.info("Aucun événement détecté pour le moment. Les flux RSS de certains think tanks n'exposent pas toujours les événements séparément.")
        st.markdown("""
**Conseils :**
- Certains think tanks ont des pages agenda séparées (non RSS)
- Vous pouvez ajouter des flux RSS d'événements spécifiques dans la configuration
- La détection se base sur des mots-clés dans les titres/descriptions
        """)
    else:
        st.success(f"**{len(tous_evenements)} événement(s) détecté(s)**")

        # Filtres
        col1, col2 = st.columns([2, 1])
        with col1:
            sources_dispos = sorted(set(e["source"] for e in tous_evenements))
            sources_choisies = st.multiselect(
                "Filtrer par think tank :",
                options=sources_dispos,
                default=sources_dispos
            )
        with col2:
            nb_max = st.slider("Nombre d'événements à afficher :", 5, 50, 20)

        evenements_filtres = [e for e in tous_evenements if e["source"] in sources_choisies][:nb_max]

        st.markdown("<hr class='section-divider'>", unsafe_allow_html=True)

        for evt in evenements_filtres:
            date_str = formater_date(evt["date"])
            titre = html.escape(str(evt["titre"]))
            source = html.escape(str(evt["source"]))
            lien = lien_http_securise(evt["lien"])
            desc_html = (
                f"<div class='event-desc'>{html.escape(tronquer(evt['description'], 300))}</div>"
                if evt["description"] else ""
            )

            st.markdown(f"""
<div class="event-card">
    <div class="event-date">📅 {date_str}</div>
    <div class="event-title"><a href="{lien}" target="_blank">{titre}</a></div>
    <div class="event-source">{source}</div>
    {desc_html}
</div>
""", unsafe_allow_html=True)


# ==============================
# SIDEBAR — INFOS
# ==============================

with st.sidebar:
    st.markdown("## 🔭 Think Tanks Monitor")
    st.markdown("---")
    st.markdown("**Publications surveillées :**")
    for nom in PUBLICATIONS_FEEDS:
        st.markdown(f"- {nom}")
    st.markdown("---")
    st.markdown("**Sources événements :**")
    for nom in EVENEMENTS_FEEDS:
        st.markdown(f"- {nom}")
    st.markdown("---")
    st.caption("Les événements sont détectés automatiquement par mots-clés dans les flux RSS.")
    st.caption("Dernière mise à jour : " + datetime.now().strftime("%d/%m/%Y %H:%M"))
