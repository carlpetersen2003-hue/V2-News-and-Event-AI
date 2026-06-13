# Think Tanks Monitor

Application Streamlit de veille RSS pour suivre les publications et événements de think tanks français et européens. L'app extrait les contenus d'articles, détecte les événements dans les flux RSS et peut générer des résumés avec l'API Mistral.

## Fonctionnalités

- Agrégation de publications depuis plusieurs flux RSS.
- Extraction du texte complet des articles avec mise en cache.
- Résumés IA en 5 points via Mistral.
- Détection d'événements par catégories et mots-clés.
- Export rapide du texte d'un article vers NotebookLM.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Pour activer les résumés IA, ajoutez une clé Mistral dans les secrets Streamlit :

```toml
# .streamlit/secrets.toml
MISTRAL_API_KEY = "votre-cle-api"
```

Un exemple est disponible dans `.streamlit/secrets.toml.example`.

Sans clé Mistral, l'application reste utilisable pour la veille RSS et affiche un message clair au moment de demander un résumé.

## Lancement

```bash
streamlit run app.py
```