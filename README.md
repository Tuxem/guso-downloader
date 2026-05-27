# GUSO Downloader

Script Python automatisant le téléchargement de toutes vos déclarations et contrats employés au format PDF depuis [guso.fr](https://www.guso.fr).

## Utilisation

### Mode interactif (hôte)

```bash
pip install playwright
playwright install chromium
python guso_downloader.py
```

1. Un navigateur Chromium s'ouvre sur la page de recherche du GUSO.
2. Connectez-vous (France Travail Connect), saisissez vos critères de dates, cliquez sur **Rechercher**.
3. Une fois sur le tableau des résultats, revenez dans le terminal et appuyez sur **ENTRÉE**.
4. Le script parcourt toutes les pages et télécharge chaque PDF dans `./telechargements_guso/`.

### Mode Docker

Le mode Docker est **headless** (sans interface graphique) : il utilise une session préalablement sauvegardée et soumet le formulaire de recherche automatiquement. Le workflow est en deux étapes :

**Étape 1 — Créer la session (une seule fois, sur l'hôte)**

```bash
pip install playwright && playwright install chromium
python guso_downloader.py   # connexion manuelle → session sauvée dans ./guso_session
```

Quittez le script après la connexion (Ctrl+C), la session est conservée dans `./guso_session`.

**Étape 2 — Télécharger via Docker**

```bash
docker compose up
```

Pour personnaliser la période de recherche, éditez la commande dans `docker-compose.yml` :

```yaml
command: >
  python guso_downloader.py
  --docker
  --date-debut 01/01/2020
  --date-fin 31/12/2025
```

Ou directement en ligne de commande :

```bash
docker compose run --rm guso-downloader \
  python guso_downloader.py --docker --date-debut 01/01/2020 --date-fin 31/12/2025
```

Les PDFs sont nommés `guso_XXXXXXXXXX.pdf` (numéro de déclaration). Les fichiers déjà présents sont ignorés — vous pouvez relancer le script sans re-télécharger.

## Structure du projet

```
guso-scraper/
├── guso_downloader.py       # Script principal
├── Dockerfile               # Image basée sur mcr.microsoft.com/playwright/python
├── docker-compose.yml       # Configuration Docker prête à l'emploi
├── guso_session/            # Profil navigateur persistant (créé au premier lancement)
├── telechargements_guso/    # PDFs téléchargés (créé automatiquement)
└── examples/
    ├── 01-search.htm        # Page de recherche par date
    ├── 02-first.htm         # Page des résultats (tableau + pagination)
    └── 03-guso.htm          # Page de détail d'une déclaration
```

## Fonctionnement détaillé

### Contexte persistant

Le script utilise `launch_persistent_context(user_data_dir="./guso_session")` : votre session est mémorisée entre les exécutions, vous n'avez à vous connecter qu'une seule fois.

### Boucle principale

Pour chaque déclaration visible dans le tableau :

1. Clique sur le lien `<a title="Visualiser la déclaration n°…">`.
2. Lit le numéro officiel depuis `<p class="decla_nb"><strong>` sur la page de détail.
3. Capture le téléchargement PDF déclenché par le bouton **Imprimer le feuillet** via `expect_download()`.
4. Sauvegarde le fichier sous `guso_[numero].pdf`.
5. Revient au tableau via le bouton **Retour** (qui porte le jeton de session Tapestry).

### Pagination

Après traitement des 10 lignes d'une page, le script cherche le bouton de page suivante avec plusieurs sélecteurs en cascade (Tapestry 5, texte "Suivant", flèches…) et recommence jusqu'à la dernière page.

### Robustesse

| Mécanisme | Détail |
|---|---|
| Pauses aléatoires | 1–2,5 s entre chaque action, 1,5–3 s entre les pages |
| `try/except` par déclaration | Un échec isolé ne stoppe pas le script |
| Re-sélection DOM à chaque tour | Évite les références obsolètes après navigation |
| Reprise automatique | Fichier déjà existant → ignoré |
| Bouton Retour Tapestry | Préféré à `page.go_back()` pour contourner le `noBack()` JS du site |

## Structure HTML du site (référence)

### Page des résultats — lien de déclaration

```html
<a title="Visualiser la déclaration n°6497054340"
   href="/webguso/commun/recherche/declarations.resultatrecherchedeclarationssal.liendeclaration/…">
  6497054340
</a>
```

### Page de détail — numéro de déclaration

```html
<p class="decla_nb">Déclaration n° <strong>6497054340</strong></p>
```

### Page de détail — bouton de téléchargement PDF

```html
<a title="Imprimer le feuillet - PDF - 148Ko"
   class="sp_btn"
   href="/webguso/employeur/declarationcalcul.lienimpression?t:state:client=…">
  Imprimer le feuillet
</a>
```

### Page de détail — bouton de retour

```html
<a title="Retour à la page précédente"
   class="sp_btn a_btn back_btn"
   href="/webguso/employeur/declarationcalcul.lienretour?t:state:client=…">
  Retour
</a>
```

> Les URLs contiennent des jetons dynamiques `t:state:client` propres à chaque session Tapestry — le script interagit toujours via le DOM, jamais en hardcodant des URLs.
