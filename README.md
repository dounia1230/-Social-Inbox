# Social Inbox

Boîte de réception unique pour les emails et les messages sociaux : tri du spam, importance et
catégorie par ML, brouillons de réponse par IA (RAG), **validation humaine obligatoire avant tout
envoi**, tableau de bord et chaîne MLOps (DVC, MLflow, CI/CD, Prometheus, Grafana, Evidently).

## Architecture

| Service | Rôle | Fonctions |
|---|---|---|
| `web` | Frontend **Next.js 15 + TypeScript** (`frontend/`), exporté en statique et servi par nginx sur http://localhost:3000 ; `/api` relayé vers la gateway | tous les écrans |
| `keycloak` (profil `keycloak`) | Serveur d'identité **OAuth2 / OpenID Connect** : utilisateurs, rôles `admin` / `agent`, connexion PKCE | F-14, sécurité |
| `api-gateway` | Seul point d'entrée (port 8000) : JWT, rôles, CORS, limitation de débit, routage, SSE `/events` | F-14 |
| `channel-service` + `channel-poller` | Telegram (long polling), Gmail (polling), faux canal de démo, idempotence, envoi par outbox | F-01, F-02, F-12 |
| `ml-inference-service` | M1 spam, M2 importance, M3 catégorie ; bundle figé ; clé API ; journal des prédictions | F-06 à F-09 |
| `draft-service` | Brouillon RAG : pgvector + Ollama (`qwen3:8b`, `nomic-embed-text`), sources citées | F-10 |
| `workflow-service` + `worker` (Celery) | États, règles de validation, risque final, audit, corrections humaines | F-11, F-15 |
| `dashboard-service` | Statistiques de `GET /stats` | F-13 |

PostgreSQL 16 + pgvector (un schéma par service), Redis (file Celery persistante + événements temps réel).

```
message reçu ─► channel-service ─► Celery ─► ml-inference (M1)
                                             spam ? ──oui──► archivé, ni brouillon ni réponse
                                             non ─► M2 + M3 ─► risque final = max(M2, règles dures, conversation)
                                                 ─► draft-service (RAG) ─► « À valider » ─► SSE vers le frontend
validation humaine (rôle vérifié côté serveur) ─► outbox ─► envoi sur le canal d'origine
```

### Règles non négociables (codées et testées)

| Règle | Où | Test |
|---|---|---|
| Aucun envoi sans approbation humaine enregistrée | `workflow/routes.py` `approve_and_send` | `test_rejected_draft_is_never_sent` |
| Agent : faible → élevé ; admin seul pour critique (403 `forbidden_risk_level`) | `common/roles.py` | `test_agent_cannot_validate_critical_but_admin_can` |
| Spam : jamais de brouillon ni de réponse | `workflow/pipeline.py` | `test_spam_never_gets_a_draft_or_a_reply` |
| Risque = max(M2, règles dures, conversation), ne baisse jamais, monte en cas de doute | `common/risk_rules.py` | `test_risk_never_lowers_within_a_conversation` |
| Texte qui tente de manipuler le niveau : ignoré (et le niveau monte) | `common/risk_rules.py` | `test_text_trying_to_lower_the_risk_is_ignored` |
| Chaque prédiction journalisée (version, date, hash, sortie) | `inference/main.py` | `test_inference_requires_api_key_and_logs_predictions` |
| Production uniquement via `ml/promote.py` (alias `champion`) | `ml/promote.py` | refus si un seuil n'est pas atteint |

## Sécurité

| Mécanisme | Où | Ce qu'il protège |
|---|---|---|
| **JWT** local (HS256, expiration 8 h) | `common/security.py`, `POST /auth/login` | Session de l'API ; mot de passe haché avec **bcrypt** |
| **OAuth2 Authorization Code + PKCE** | `frontend/lib/oidc.ts` | Connexion par Keycloak : l'application ne voit jamais le mot de passe ; un code volé est inutilisable sans le `code_verifier` ; `state` contre le CSRF |
| **Keycloak** (OpenID Connect) | `keycloak/realm-social-inbox.json` | Comptes, rôles `admin`/`agent`, protection contre la force brute, déconnexion unique |
| Gateway = **serveur de ressources OAuth2** | `gateway/auth.py` | Vérifie le JWT Keycloak (RS256) avec les clés publiques **JWKS**, l'émetteur (`iss`), le client (`azp`), l'expiration ; lit les rôles du jeton |
| **RBAC côté serveur** | `common/roles.py`, `workflow/routes.py` | Agent : faible → élevé ; admin seul pour critique (403 `forbidden_risk_level`), quel que soit le frontend |
| Clés de service | `X-Internal-Key`, `X-API-Key` | Seule la gateway (et le worker) appelle les services internes ; le service ML exige sa clé |
| Limitation de débit | `gateway/main.py` | 10 tentatives de connexion par minute et par IP |
| Données client = données | `common/risk_rules.py`, `drafts/main.py` | Un texte qui tente de manipuler le niveau ou l'IA est ignoré (et le niveau monte) |
| Échappement | React | Le texte des clients ne peut pas injecter de HTML (XSS) |
| Secrets | `.env` (ignoré par Git) | Aucun secret dans le code |

### Activer Keycloak

```powershell
# dans .env : KEYCLOAK_ENABLED=true
docker compose --profile keycloak up -d --build
```

Puis http://localhost:3000 → **Se connecter avec Keycloak** → compte `admin` / `admin123` ou `agent` / `agent123`.
Console d'administration Keycloak : http://localhost:8080 (`KC_BOOTSTRAP_ADMIN_*` du `.env`).
Le login local reste disponible (démo sans Keycloak).

## Lancer le projet

Prérequis : Docker Desktop. Facultatif : Ollama (sinon les brouillons utilisent un modèle de réponse).

```powershell
copy .env.example .env                         # puis changer les secrets
docker compose up -d --build                   # application
docker compose --profile mlops up -d --build   # + MLflow (5000), Prometheus (9090), Grafana (3001)
```

| URL | Quoi |
|---|---|
| **http://localhost:3000** | **Interface** (bouton « Simuler un message client » en admin) |
| http://localhost:8080 | Keycloak (profil `keycloak`) |
| http://localhost:8000/docs | API (Swagger) |
| http://localhost:5000 | MLflow : runs et registre des modèles |
| http://localhost:9090/alerts | Prometheus : alertes |
| http://localhost:3001 | Grafana (identifiants `GRAFANA_ADMIN_*` du `.env`) |

Comptes de démo : `admin@social-inbox.local / admin123`, `agent@social-inbox.local / agent123`.

### Ollama (brouillons IA)

```powershell
ollama pull qwen3:8b
ollama pull nomic-embed-text
```

### Canaux réels (facultatif)

| Canal | Étapes |
|---|---|
| Telegram | Créer un bot avec @BotFather, mettre le token dans `TELEGRAM_BOT_TOKEN` du `.env`, puis `docker compose up -d` |
| Gmail | Suivre la configuration OAuth ci-dessous. |

#### Connecter Gmail sur le poste local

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
`docker compose up -d channel-service channel-poller`. L'import préserve le statut de lecture et ajoute
`SocialInboxImported` après stockage et mise en file. La commande locale
`poetry run python backend/services/channel-service/channel/gmail_auth.py` reste utilisable. Son fichier
`secrets/gmail_token.json` est lu en l'absence d'un jeton obtenu par le bouton.

L'interface, l'API et PostgreSQL écoutent sur le loopback par défaut (`APP_BIND_IP=127.0.0.1`).
Si le port 8000 est occupé, `APP_API_PORT` change le port publié de l'API sans changer l'adresse de l'interface.

#### Mode autonome sur Vercel

Le dépôt contient également un adaptateur Next.js autonome pour Vercel (`frontend/server/api.ts`).
Il n’est pas utilisé par l’export statique Docker ; le mode Docker et la gateway Python restent inchangés.
Dans Vercel, définissez **Root Directory** sur `frontend`, utilisez le preset **Next.js** et laissez
`npm run build` comme commande de build (configuration incluse dans `frontend/vercel.json`).
Vercel active automatiquement le mode autonome ; pour le
lancer localement, utilisez `SOCIAL_INBOX_SERVER=1 npm run dev` depuis `frontend/` (PowerShell :
`$env:SOCIAL_INBOX_SERVER='1'; npm run dev`). Retirez `NEXT_PUBLIC_API_URL` pour utiliser l’API locale.

Variables côté serveur (ne jamais les committer) :

| Variable | Rôle |
|---|---|
| `APP_ADMIN_PASSWORD` | Mot de passe administrateur sécurisé ; requis pour les intégrations réelles |
| `APP_ADMIN_EMAIL` | Facultatif ; par défaut `admin@social-inbox.local` |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Client OAuth Google de type **Application Web** |
| `GOOGLE_REDIRECT_URI` | URI exacte, par exemple `https://votre-domaine/api/v1/integrations/gmail/callback` |
| `GMAIL_ACCOUNT` | Adresses autorisées séparées par des virgules, par exemple `first@example.com,second@example.com` ; `GMAIL_ACCOUNTS` est aussi accepté |
| `INTEGRATION_SECRET` | Facultatif ; clé indépendante de chiffrement des cookies (sinon le secret Google est utilisé) |
| `GMAIL_QUERY` | Facultatif ; par défaut `in:inbox is:unread` |
| `TELEGRAM_BOT_TOKEN` | Facultatif ; token du bot Telegram |

Activez l’API Gmail dans Google Cloud et ajoutez l’URI de redirection exacte. Si le consentement est
en mode test, ajoutez chaque adresse aux utilisateurs de test Google. Sur **Canaux et équipe**,
connectez chaque compte séparément : les connexions, imports et réponses restent associés à leur
compte d’origine. Les jetons OAuth sont chiffrés dans des cookies HTTP-only ; l’adaptateur autonome
conserve l’état de démonstration dans le navigateur et ne remplace pas la base PostgreSQL du mode Docker.

Pour les tests sans appels externes : `npm ci && npm test` depuis `frontend/`.

#### PDF et CV reçus par Gmail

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

Sans compte externe, le **faux canal** fait tout : `POST /api/v1/dev/fake-message` (admin).

## Chaîne ML (sur ton PC)

```powershell
poetry install --with ml,dev --no-root
$env:MLFLOW_TRACKING_URI="http://localhost:5000"     # MLflow du profil mlops
$env:PYTHONUTF8="1"                                # sortie UTF-8 des processus DVC et MLflow sous Windows

poetry run python -m ml.data          # (re)génère data/messages.csv, identique à chaque fois
poetry run dvc repro                  # validate (Pandera) → prepare → train (MLflow) → evaluate
poetry run dvc metrics show           # seuils de promotion
poetry run python -m ml.promote       # décision humaine → alias champion → bundle figé
docker compose up -d --build ml-inference-service
poetry run python -m ml.promote --rollback   # retour à la version précédente
docker compose up -d --build ml-inference-service
```

Sous Linux ou macOS avec Bash, `python3.12 -m venv .venv` puis `source .venv/bin/activate`
préparent l'environnement virtuel. Sous Git Bash avec Python 3.12 déjà sélectionné, utiliser
`python -m venv .venv` puis `source .venv/Scripts/activate`. Dans les deux cas, installer les
versions verrouillées avec `poetry install --with ml,dev --no-root`.

Le retour arrière utilise le champion enregistré au moment de la promotion et prépare les trois
artefacts avant de changer les alias. Pour les anciennes promotions, la commande utilise les dates
de promotion enregistrées dans MLflow. Prévoir un seul opérateur de promotion par registre.

| Modèle | Méthode | Référence | Seuil de promotion | Test |
|---|---|---|---|---|
| M1 spam/phishing | TF-IDF + régression logistique (comparée à Naive Bayes) | mots-clés | faux positifs < 1 %, rappel phishing ≥ 95 % | 0,0 % / 100 % |
| M2 importance | TF-IDF + régression logistique + règles dures | règles seules (94 %) | rappel élevé+critique ≥ 99 % | 100 % |
| M3 catégorie | TF-IDF + régression logistique (6 classes) | mots-clés (0,68) | macro-F1 ≥ 0,85 | 0,96 |

Les données sont des messages de démonstration annotés (FR/EN), générés par `ml/data.py` avec du bruit
d'annotation réaliste. On peut ajouter des corpus publics (SpamAssassin, Enron-Spam) au même CSV : le
contrat Pandera vérifie chaque ligne. Découpage par conversation et par date (les plus récentes en test).

DVC : le remote par défaut est un dossier local (`../social-inbox-dvc-storage`). Pour partager les
données avec l'équipe : `dvc remote add -d gdrive gdrive://<id-du-dossier>` puis `dvc push`.
Le laboratoire [MinIO](#stockage-dvc-avec-minio) fournit aussi un remote S3 local.

## Surveillance

```powershell
poetry run python monitoring/drift.py --simulate    # dérive simulée (fraude crypto en anglais)
poetry run python monitoring/drift.py               # vraie semaine, via l'API
```

Le rapport `monitoring/reports/drift_report.html` s'ouvre dans un navigateur ; `drift_status.json` est
lu par `ml-inference-service` → Prometheus → alerte `DataDriftDetected` et tuile rouge dans Grafana.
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
uv tool run --from 'prefect==3.7.2' --with 'sqlalchemy>=2.0,<2.1' --with 'fastapi==0.115.14' prefect server start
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

## Laboratoires complémentaires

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

## Tests

```powershell
poetry run pytest -q        # tests du code métier, des données et des services
poetry run ruff check .
```

## Recette (6 scénarios du cahier des charges)

| # | Scénario | Comment le montrer |
|---|---|---|
| 1 | Message Telegram visible en < 3 s avec spam, importance, catégorie | Écrire au bot (ou « Simuler un message client ») : il apparaît dans la boîte de réception en temps réel |
| 2 | Un spam n'a ni brouillon ni réponse | Simuler « Phishing » : il va dans l'écran Spam, sans brouillon |
| 3 | Brouillon refusé jamais envoyé ; validé → canal d'origine | « Rejeter » sur un message, « Approuver et envoyer » sur un autre |
| 4 | `dvc pull` + `dvc repro` → même modèle et mêmes métriques | `dvc repro` puis `dvc metrics show` |
| 5 | Retour au modèle précédent en < 5 min, version visible | `ml.promote --rollback`, rebuild, `GET /ops/predictions` |
| 6 | Dérive simulée → rapport Evidently + alerte Grafana | `drift.py --simulate`, puis Grafana |

## Hors périmètre du 30 décembre

WhatsApp, Facebook, Instagram, LinkedIn (affichés « Action requise »), Outlook, OCR et prise en charge
des pièces jointes autres que les PDF Gmail.

## Frontend en développement

La direction visuelle reprend le [prototype Social Inbox](https://github.com/adamaghzad/Social-Inbox-).

```powershell
cd frontend
npm install
copy .env.example .env.local      # NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
npm run dev                       # http://localhost:3000, rechargement à chaud
```
