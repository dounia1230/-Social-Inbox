# Social Inbox

Social Inbox rassemble les messages Gmail et Telegram dans une boîte de validation pour les équipes
de support. L'application détecte le spam, estime le risque, classe les messages et propose des
brouillons de réponse à partir de la base de connaissances ou d'un PDF joint. **Chaque envoi exige
une validation humaine.**

- [Démarrage rapide](#démarrage-rapide)
- [Architecture microservices](#architecture-microservices)
- [Canaux et pièces jointes](#canaux-et-pièces-jointes)
- [Chaîne MLOps](#chaîne-mlops)
- [Tableaux de bord et surveillance](#tableaux-de-bord-et-surveillance)
- [Développement et tests](#développement-et-tests)
- [Déploiements et laboratoires](#déploiements-et-laboratoires)
- [Recette de démonstration](#recette-de-démonstration)

## Démarrage rapide

Docker Desktop suffit pour lancer l'application et importer des messages simulés. Exécuter les
commandes suivantes depuis la racine du dépôt. Les paramètres privés se règlent dans `.env`.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build --wait
```

Ouvrir [Social Inbox](http://localhost:3000) et se connecter avec le compte administrateur de
démonstration `admin@social-inbox.local` et le mot de passe `admin123`. Dans la **Boîte de validation**,
cliquer sur **Simuler un message client**. Le compte `agent@social-inbox.local` utilise `agent123`
dans la configuration de démonstration.

La [documentation Swagger](http://localhost:8000/docs) est accessible sur le port API par défaut.
Si ce port est occupé, définir `APP_API_PORT` dans `.env`. Le frontend, l'API et PostgreSQL
écoutent sur la boucle locale par défaut. `docker compose ps` affiche l'état des services.

### Activer la génération avec Ollama

Lancer Ollama sur la machine hôte, puis télécharger les modèles configurés par défaut.

```powershell
ollama pull qwen3:8b
ollama pull nomic-embed-text
```

`qwen3:8b` rédige les réponses et `nomic-embed-text` produit les embeddings pour la base de
connaissances. En cas d'indisponibilité d'Ollama, les messages sans PDF peuvent recevoir un modèle de
réponse et les messages avec PDF peuvent être traités manuellement.

## Architecture microservices

```mermaid
flowchart TB
    Team["Agent ou administrateur"] --> Web
    Providers["Gmail et Telegram"] -->|Messages entrants| Poller

    subgraph Docker["Application Docker Compose"]
        Web["Next.js et nginx"] -->|"/api"| Gateway["API Gateway"]
        Gateway --> Channel["Channel Service"]
        Gateway --> Workflow["Workflow Service"]
        Gateway --> Dashboard["Dashboard Service"]
        Dashboard -->|Données métier| Workflow

        Poller["Channel Poller"] -->|Analyse des PDF| ClamAV["ClamAV"]
        Poller -->|Stocke les messages| DB[("PostgreSQL et pgvector")]
        Poller -->|Planifie le traitement| Redis[("Redis")]
        Redis -->|File Celery| Worker["Worker Celery"]
        Worker -->|Lit le message et ses PDF| Channel
        Worker -->|Spam, importance, catégorie| ML["ML Inference Service"]
        Worker -->|Demande un brouillon| Draft["Draft Service"]

        Channel --> DB
        Workflow --> DB
        Worker -->|Schéma workflow| DB
        ML -->|Journal des prédictions| DB
        Draft -->|Base de connaissances| DB
        Workflow -->|Envoi après validation| Channel
    end

    Channel -->|Réponses approuvées| Providers
    Draft -->|Génération et embeddings| Ollama["Ollama local"]
```

| Service | Responsabilité | Exigences |
|---|---|---|
| `web` | Interface Next.js et TypeScript exportée en statique, servie par nginx | Tous les écrans |
| `api-gateway` | Authentification, routage HTTP, CORS et événements SSE | F-14 |
| `channel-service` et `channel-poller` | Import Gmail et Telegram, simulation, traitement des PDF et envoi via l'outbox | F-01, F-02, F-12 |
| `ml-inference-service` | Modèles M1, M2 et M3, bundle versionné et journal des prédictions | F-06 à F-09 |
| `draft-service` | Rédaction RAG et citations des sources | F-10 |
| `workflow-service` et `worker` | Analyse, risque final, validation, audit et corrections humaines | F-11, F-15 |
| `dashboard-service` | Calcul des statistiques à partir des données du workflow | F-13 |
| `keycloak` (profil facultatif) | Identité OAuth2 / OpenID Connect, connexion PKCE et rôles | F-14 |

Les services propriétaires de données utilisent des schémas dédiés dans une instance PostgreSQL 16
avec pgvector. Redis transporte les tâches Celery et les événements que la gateway transmet au
frontend via SSE. Les liens vers Grafana, Prometheus, MLflow et Prefect se trouvent dans la section
[Tableaux de bord et surveillance](#tableaux-de-bord-et-surveillance).

### Règles métier et validation

| Règle | Où | Test |
|---|---|---|
| L'approbation humaine est enregistrée avant l'envoi | `workflow/routes.py` `approve_and_send` | `test_rejected_draft_is_never_sent` |
| Un agent peut valider jusqu'au risque élevé. Le niveau critique revient à l'administrateur. | `common/roles.py` | `test_agent_cannot_validate_critical_but_admin_can` |
| Le spam est dirigé vers l'écran **Spam** avant la rédaction | `workflow/pipeline.py` | `test_spam_never_gets_a_draft_or_a_reply` |
| Risque = max(M2, règles dures, conversation), ne baisse jamais, monte en cas de doute | `common/risk_rules.py` | `test_risk_never_lowers_within_a_conversation` |
| Une tentative de manipulation du niveau relève le risque | `common/risk_rules.py` | `test_text_trying_to_lower_the_risk_is_ignored` |
| Chaque prédiction journalisée (version, date, hash, sortie) | `inference/main.py` | `test_inference_requires_api_key_and_logs_predictions` |
| Production uniquement via `ml/promote.py` (alias `champion`) | `ml/promote.py` | refus si un seuil n'est pas atteint |

### Sécurité

| Mécanisme | Où | Ce qu'il protège |
|---|---|---|
| **JWT** local (HS256, expiration 8 h) | `common/security.py`, `POST /api/v1/auth/login` | Session de l'API et mots de passe hachés avec **bcrypt** |
| **OAuth2 Authorization Code + PKCE** | `frontend/lib/oidc.ts` | Connexion sur la page Keycloak, échange du code lié au `code_verifier` et protection CSRF par `state` |
| **Keycloak** (OpenID Connect) | `keycloak/realm-social-inbox.json` | Comptes, rôles `admin`/`agent`, protection contre la force brute, déconnexion unique |
| **Validation du JWT Keycloak** | `gateway/auth.py` | Vérification de la signature RS256 via **JWKS**, de l'émetteur (`iss`), du client (`azp`) et de l'expiration. Les rôles proviennent du jeton. |
| **RBAC côté serveur** | `common/roles.py`, `workflow/routes.py` | Vérification du rôle avant chaque validation, avec le code `forbidden_risk_level` en cas de refus |
| Clés de service | `X-Internal-Key`, `X-API-Key` | Authentification des appels internes et clé dédiée au service d'inférence |
| Limitation de débit | `gateway/main.py` | 10 tentatives de connexion par minute et par IP |
| Messages et PDF traités comme des données | `common/risk_rules.py`, `drafts/main.py` | Les règles de risque et les instructions de rédaction restent sous le contrôle de l'application |
| Échappement | React | Le texte des clients ne peut pas injecter de HTML (XSS) |
| Secrets et jetons Gmail | `.env`, `secrets/`, volume `gmail-auth` | Stockage local, hors du dépôt Git |

## Canaux et pièces jointes

### Connecter Gmail sur le poste local

1. Dans Google Cloud, activer l'API Gmail, configurer l'écran de consentement OAuth et créer un client
   **Application de bureau**. Si l'application est en mode test, ajouter l'adresse Gmail à **Audience → Utilisateurs
   de test**. [Guide Gmail de Google](https://developers.google.com/workspace/gmail/api/quickstart/python)
2. Enregistrer le JSON du client dans `secrets/gmail_credentials.json`.
3. Ouvrir Social Inbox sur `http://localhost:3000` avec un compte administrateur, puis utiliser
   **Canaux et équipe → Gmail API → Connecter Gmail**. Sélectionner l'adresse Gmail ajoutée aux
   utilisateurs de test et autoriser l'accès. Au retour dans Social Inbox, **Tester la connexion**
   vérifie le compte. L'autorisation est stockée dans le volume Docker `gmail-auth`, et le poller
   utilise le nouveau jeton sans redémarrage.
4. Envoyer un message d'essai au compte Gmail et attendre son affichage dans la boîte de validation.
   Une approbation explicite déclenche l'envoi d'une réponse.

Par défaut, `GMAIL_QUERY` correspond aux messages non lus de la boîte de réception. Pour limiter un
essai aux messages portant le libellé Gmail `social-inbox-test`, renseigner
`GMAIL_QUERY=in:inbox label:social-inbox-test` dans `.env` **avant** de lancer
`docker compose up -d channel-service channel-poller`. L'import préserve le statut de lecture
et applique le libellé `SocialInboxImported` une fois le message stocké. La commande locale
`poetry run python backend/services/channel-service/channel/gmail_auth.py` reste utilisable. Son fichier
`secrets/gmail_token.json` est lu en l'absence d'un jeton obtenu par le bouton.

### Connecter Telegram

Créer un bot avec [BotFather](https://t.me/BotFather), renseigner `TELEGRAM_BOT_TOKEN` dans
`.env`, puis lancer `docker compose up -d`. Utiliser **Canaux et équipe** pour vérifier le statut
de la connexion.

### PDF et CV reçus par Gmail

Les nouveaux emails Gmail conservent leurs fichiers PDF (jusqu'à 10 Mio). Le service local ClamAV doit
terminer l'analyse avant que le téléchargement soit disponible. Un PDF sans texte extractible reste
consultable si l'analyse a réussi. Les fichiers protégés ou illisibles sont signalés dans le message.

Seul un administrateur peut consulter les PDF et accéder à **Candidats**. Le type de document est
suggéré à partir du nom, de l'objet et du texte disponible. La confirmation ou l'ajout manuel se fait
depuis **Candidats** ou depuis la pièce jointe dans l'email. Aucun score de recrutement n'est généré.

Pour les nouveaux e-mails avec PDF, l'application attend l'analyse des pièces jointes avant de
générer le premier brouillon. Ollama utilise les passages pertinents et cite le fichier et la page.
Il lit jusqu'aux cinq premières pages de trois PDF avec du texte sélectionnable. L'administrateur
peut utiliser **Rédiger à partir des PDF** pour régénérer un brouillon. Si la génération échoue,
l'application conserve le brouillon en cours ou propose la rédaction manuelle. Le brouillon PDF
reste réservé aux administrateurs et l'envoi exige toujours une approbation humaine. Cette fonction
utilise l'API Python de la stack Docker.

Pour récupérer les PDF d'un email déjà importé, retirer son libellé Gmail `SocialInboxImported`
et s'assurer qu'il correspond à `GMAIL_QUERY`. Le même email ne crée pas de doublon.

## Chaîne MLOps

### Entraînement et évaluation

Installer Python 3.12 et Poetry. Pour suivre les exécutions dans MLflow, démarrer le
[profil de surveillance](#tableaux-de-bord-et-surveillance) avant d'exécuter ces commandes.

```powershell
poetry install --with ml,dev --no-root
$env:MLFLOW_TRACKING_URI = 'http://localhost:5000'
$env:PYTHONUTF8 = '1'

poetry run python -m ml.data
poetry run dvc repro
poetry run dvc metrics show
```

Sous Linux ou macOS avec Bash, `python3.12 -m venv .venv` puis `source .venv/bin/activate`
préparent l'environnement virtuel. Sous Git Bash avec Python 3.12 déjà sélectionné, utiliser
`python -m venv .venv` puis `source .venv/Scripts/activate`. Dans les deux cas, installer les
versions verrouillées avec `poetry install --with ml,dev --no-root`.

Le pipeline DVC valide les données avec Pandera, prépare les jeux de données, entraîne les modèles
et évalue le candidat. MLflow enregistre les paramètres, les métriques et les artefacts.

| Modèle | Méthode | Référence | Seuil de promotion | Résultat sur le jeu de démonstration |
|---|---|---|---|---|
| M1 spam/phishing | TF-IDF + régression logistique (comparée à Naive Bayes) | mots-clés | faux positifs < 1 %, rappel phishing ≥ 95 % | 0,0 % / 100 % |
| M2 importance | TF-IDF + régression logistique + règles dures | règles seules (94 %) | rappel élevé+critique ≥ 99 % | 100 % |
| M3 catégorie | TF-IDF + régression logistique (6 classes) | mots-clés (0,68) | macro-F1 ≥ 0,85 | 0,96 |

Les données sont des messages de démonstration annotés (FR/EN), générés par `ml/data.py` avec du bruit
d'annotation simulé. Le CSV peut également intégrer des corpus publics comme SpamAssassin ou Enron-Spam.
Pandera vérifie chaque ligne. Le découpage se fait par conversation et par date, avec les conversations
les plus récentes dans le jeu de test.

Le remote DVC par défaut est le dossier `../social-inbox-dvc-storage`. Pour partager les données de
démonstration, configurer un remote d'équipe avec `dvc remote add -d gdrive gdrive://<id-du-dossier>`,
puis lancer `dvc push`. Le laboratoire [MinIO](#stockage-dvc-avec-minio) fournit aussi un remote S3 local.

### Promotion et retour arrière

La promotion vérifie les seuils, demande une confirmation, déplace l'alias `champion` dans le registre
et exporte le bundle chargé par le service d'inférence.

```powershell
poetry run python -m ml.promote
docker compose up -d --build ml-inference-service
```

Pour restaurer la version précédente, lancer `poetry run python -m ml.promote --rollback`, puis
reconstruire le service d'inférence avec la même commande Compose. La commande prépare les trois
artefacts avant de changer les alias. Pour les anciennes promotions, elle utilise les dates
enregistrées dans MLflow. Prévoir un seul opérateur de promotion par registre.

## Tableaux de bord et surveillance

```powershell
docker compose --profile mlops up -d --build mlflow prometheus grafana
```

| Interface | Ce qu'elle affiche |
|---|---|
| [Statistiques Social Inbox](http://localhost:3000/stats/) | Volume de messages, risques et réponses |
| [Grafana](http://localhost:3001/d/social-inbox/social-inbox-e28093-services-et-modeles) | Santé des services, latence, erreurs, file Celery, prédictions et dérive. Connexion avec les valeurs `GRAFANA_ADMIN_USER` et `GRAFANA_ADMIN_PASSWORD` du `.env`. |
| [Prometheus](http://localhost:9090/targets) | Cibles collectées et [règles d'alerte](http://localhost:9090/alerts) |
| [MLflow](http://localhost:5000) | Dans **Model training → Training runs**, les résultats d'entraînement et d'évaluation. Le [registre](http://localhost:5000/#/models) affiche les versions des modèles. |
| [Prefect](http://127.0.0.1:4200) | Exécutions des tâches de surveillance et d'entraînement, après démarrage du serveur Prefect |
| Evidently | Rapport HTML local dans `monitoring/reports/drift_report.html`, après collecte ou simulation |

```mermaid
flowchart LR
    Prefect["Prefect"] -->|Orchestre| DVC["Entraînement DVC"]
    Prefect -->|Orchestre| Evidently["Rapport Evidently"]
    DVC -->|Journalise les runs| MLflow["MLflow Tracking et Model Registry"]
    MLflow -.->|Bundle exporté après promotion| Inference["ML Inference Service"]
    Evidently -->|Indicateurs de dérive| Inference
    Prometheus["Prometheus"] -->|Collecte /metrics| Inference
    Prometheus -->|Collecte /metrics| API["Autres services FastAPI"]
    Grafana["Grafana"] -->|Interroge| Prometheus
```

### Générer un rapport Evidently

```powershell
poetry run python monitoring/drift.py --simulate   # échantillon synthétique
poetry run python monitoring/drift.py              # messages de la semaine via l'API
```

Le script utilise les paramètres `SEED_ADMIN_EMAIL` et `SEED_ADMIN_PASSWORD` de l'environnement.
Définir `MONITORING_API_URL` si l'API utilise un port différent de 8000. Les deux modes écrivent le
rapport HTML et `drift_status.json`. Le service d'inférence expose ce résultat à Prometheus et
l'alerte `DataDriftDetected` apparaît dans Grafana quand la dérive est détectée.

`quality_status.json` évalue les champs corrigés par les agents face aux prédictions d'origine, par
version de modèle. Le rapport indique la taille de chaque échantillon. Les anciens messages sans
instantané du modèle apparaissent séparément avec la source `workflow`. Sans correction critique,
le rappel critique reste indisponible. La simulation ne modifie pas le rapport de qualité réelle.

Grafana affiche aussi la longueur de la file Redis et les messages analysés par le worker. Les alertes
couvrent l'arrêt d'un service, une latence p95 > 300 ms, des erreurs > 2 %, la dérive, un taux de
correction humaine > 15 % sur 7 jours et un rappel critique mesuré < 99 %.

### Orchestration Prefect

Après `dvc pull` ou `dvc repro`, lancer l'application Compose et installer le groupe optionnel.
Dans un premier terminal depuis la racine, démarrer le serveur local avec `uv`. Son environnement
séparé utilise SQLAlchemy 2.0 pour le planificateur Prefect.

```powershell
poetry install --with ml,orchestration --no-root
uv tool run --from 'prefect==3.7.2' --with 'sqlalchemy>=2.0,<2.1' --with 'fastapi==0.115.14' prefect server start --host 127.0.0.1 --port 4200
```

Dans un second terminal, enregistrer les déploiements et laisser le processus en cours pour exécuter
les runs planifiés. Le rapport hebdomadaire s'exécute le lundi à 08 h UTC. Il utilise les identifiants
administrateur du `.env`. Si l'API est sur un autre port, définir `MONITORING_API_URL`.

```powershell
$env:PREFECT_API_URL = 'http://127.0.0.1:4200/api'
$env:MLFLOW_TRACKING_URI = 'http://127.0.0.1:5000'
$env:PYTHONUTF8 = '1'
poetry run python -m monitoring.flows
```

Depuis l'interface Prefect (`http://127.0.0.1:4200`), lancer `weekly` à la demande ou `train-candidate`
pour exécuter les étapes DVC. La promotion garde sa commande et sa validation manuelle.

## Développement et tests

### Frontend en développement

La direction visuelle reprend le [prototype Social Inbox](https://github.com/adamaghzad/Social-Inbox-).

```powershell
cd frontend
npm ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm run dev
```

En développement, `NEXT_PUBLIC_API_URL` pointe vers la gateway Docker. Ajuster le port si nécessaire.
Si le conteneur `web` écoute déjà sur le port 3000, l'arrêter avec `docker compose stop web`
depuis la racine du dépôt avant de lancer le serveur de développement.

### Tests locaux

Depuis la racine du dépôt, installer les dépendances avec `poetry install --with ml,dev --no-root`.

```powershell
poetry run ruff check .
poetry run pytest -q
```

Dans `frontend/`, lancer `npm ci`, `npm run typecheck` et `npm test`. Le workflow
[CI](.github/workflows/ci.yml) vérifie aussi le contrat de données et construit les images Docker.

## Déploiements et laboratoires

### Activer Keycloak

Définir `KEYCLOAK_ENABLED=true` dans `.env`, puis démarrer le profil dédié.

```powershell
docker compose --profile keycloak up -d --build
```

Dans [Social Inbox](http://localhost:3000), sélectionner **Se connecter avec Keycloak**. Les comptes
de démonstration du realm sont `admin` avec `admin123` et `agent` avec `agent123`.
La [console d'administration Keycloak](http://localhost:8080) utilise les variables
`KC_BOOTSTRAP_ADMIN_*` de `.env`. Le formulaire de connexion locale reste accessible.

### Mode autonome sur Vercel

L'adaptateur Next.js autonome pour Vercel se trouve dans `frontend/server/api.ts`. Dans Vercel,
définir **Root Directory** sur `frontend`, sélectionner le preset **Next.js** et conserver
`npm run build` comme commande de build (configuration incluse dans `frontend/vercel.json`).
Vercel active automatiquement le mode autonome. Pour le lancer dans PowerShell, définir
`$env:SOCIAL_INBOX_SERVER = '1'` puis lancer `npm run dev` depuis `frontend/`. Supprimer
`NEXT_PUBLIC_API_URL` de `frontend/.env.local` pour que le navigateur utilise l'API autonome.

Les variables suivantes se configurent côté serveur dans Vercel.

| Variable | Rôle |
|---|---|
| `APP_ADMIN_PASSWORD` | Mot de passe administrateur requis pour les intégrations réelles |
| `APP_ADMIN_EMAIL` | Adresse facultative. Valeur par défaut `admin@social-inbox.local`. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Client OAuth Google de type **Application Web** |
| `GOOGLE_REDIRECT_URI` | URI exacte, par exemple `https://votre-domaine/api/v1/integrations/gmail/callback` |
| `GMAIL_ACCOUNT` ou `GMAIL_ACCOUNTS` | Adresses autorisées séparées par des virgules, par exemple `first@example.com,second@example.com` |
| `INTEGRATION_SECRET` | Clé facultative de chiffrement des cookies. Par défaut, le secret Google sert de clé. |
| `GMAIL_QUERY` | Filtre facultatif. Valeur par défaut `in:inbox is:unread`. |
| `TELEGRAM_BOT_TOKEN` | Jeton facultatif du bot Telegram |

Activer l'API Gmail dans Google Cloud et ajouter l'URI de redirection exacte. Si le consentement est
en mode test, ajouter chaque adresse aux utilisateurs de test Google. Sur **Canaux et équipe**,
connecter chaque compte séparément. Les connexions, les imports et les réponses restent associés à
leur compte d'origine. Les jetons OAuth sont chiffrés dans des cookies HTTP-only et l'état de
démonstration est stocké dans le navigateur.

### Kubernetes local avec kind et Terraform

Installer `kind`, `kubectl` et Terraform 1.8 ou plus, puis utiliser Docker en mode conteneurs Linux.
Le laboratoire déploie l'interface, les six services FastAPI, le worker Celery, PostgreSQL et Redis
dans un cluster kind dédié. Utiliser le simulateur de messages pour la recette locale.

```powershell
kind create cluster --name social-inbox-lab --config lab/kind/cluster.yaml --kubeconfig lab/kind/kubeconfig
docker compose -p social-inbox build web api-gateway channel-service workflow-service ml-inference-service draft-service dashboard-service
docker compose pull postgres redis
$platform = 'linux/' + (docker info --format '{{.Architecture}}').Replace('x86_64','amd64').Replace('aarch64','arm64')
$images = Join-Path ([System.IO.Path]::GetTempPath()) 'social-inbox-lab-images.tar'
docker image save --platform $platform --output $images social-inbox-web:latest social-inbox-api-gateway:latest social-inbox-channel-service:latest social-inbox-workflow-service:latest social-inbox-ml-inference-service:latest social-inbox-draft-service:latest social-inbox-dashboard-service:latest pgvector/pgvector:pg16 redis:7-alpine
kind load image-archive --name social-inbox-lab $images
terraform -chdir=lab/kind/terraform init
terraform -chdir=lab/kind/terraform apply
kubectl --kubeconfig lab/kind/kubeconfig -n social-inbox port-forward svc/web 3002:80
```

Ouvrir `http://127.0.0.1:3002` et se connecter avec `admin@social-inbox.local` et le mot de passe
saisi dans Terraform. Les canaux externes, Keycloak, Ollama et le profil de monitoring restent
disponibles dans la stack Compose. L'état Terraform contient les secrets du cluster local.
Pour supprimer le laboratoire et ses données, lancer `terraform -chdir=lab/kind/terraform destroy`
puis `kind delete cluster --name social-inbox-lab --kubeconfig lab/kind/kubeconfig`.

### Feast

Avec le CSV DVC disponible et `uv` installé, lancer `uv run --script lab/feast/demo.py`.
L'exemple publie les caractéristiques numériques des messages de démonstration dans Parquet et SQLite,
puis vérifie la même lecture historique et en ligne à partir de `message_id`.

### Stockage DVC avec MinIO

Renseigner `MINIO_ROOT_USER` et `MINIO_ROOT_PASSWORD` dans `.env`, puis définir `AWS_ACCESS_KEY_ID`
et `AWS_SECRET_ACCESS_KEY` avec ces mêmes valeurs dans le terminal.

```powershell
poetry install --with ml,storage --no-root
docker compose -f compose.storage.yaml up -d --build --wait
poetry run python lab/storage/init_bucket.py
poetry run dvc push -r minio
poetry run dvc pull -r minio
```

La configuration garde le remote DVC local par défaut. Le labo MinIO écoute sur le port 9000 en local.

## Recette de démonstration

| # | Scénario | Comment le montrer |
|---|---|---|
| 1 | Message Telegram analysé et visible en moins de 3 s selon l'objectif de recette | Écrire au bot ou cliquer sur **Simuler un message client** et vérifier le spam, l'importance et la catégorie. |
| 2 | Spam filtré avant la rédaction | Simuler **Phishing** et vérifier son classement dans **Spam**. |
| 3 | Envoi après validation humaine | Cliquer sur **Rejeter** pour un brouillon et sur **Approuver et envoyer** pour un autre. Vérifier le statut et le canal d'origine. |
| 4 | Entraînement reproductible | Récupérer les données avec `dvc pull`, relancer `dvc repro` et comparer les résultats avec `dvc metrics show`. |
| 5 | Retour au modèle précédent en moins de 5 min selon l'objectif de recette | Exécuter `poetry run python -m ml.promote --rollback`, reconstruire le service d'inférence et vérifier la version via `GET /api/v1/ops/predictions`. |
| 6 | Rapport de dérive et alerte | Exécuter `poetry run python monitoring/drift.py --simulate`, ouvrir le rapport Evidently et vérifier l'alerte dans Grafana. |

### Périmètre de la démonstration

WhatsApp, Facebook, Instagram, LinkedIn (affichés « Action requise »), Outlook, OCR et prise en charge
des pièces jointes autres que les PDF Gmail.
