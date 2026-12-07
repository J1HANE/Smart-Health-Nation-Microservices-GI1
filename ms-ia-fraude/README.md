# ms-ia-fraude (Groupe 1)

## Rôle
Microservice intelligent d'audit médico-financier des remboursements AMO (CNSS / DMFAR / CNOPS) :
* Vérifie la cohérence des actes facturés (codage NGAP, montants TNR, doublons de dates/praticiens).
* Croise si disponible avec le DPI clinique (HL7 FHIR) pour confirmer la réalité de l'acte.
* Applique des modèles de détection d'anomalies (**Isolation Forest** / **Graph Neural Networks**) et génère un score explicable pour la supervision humaine.

## Endpoints Exposés
* `GET /health` : État du service
* `POST /api/v1/fraude/analyze` : Exécute le contrôle de cohérence entre une FSE et le DPI simulé.

## Démo avec Docker Compose

Depuis la racine du dépôt, avec Docker démarré :

```bash
docker compose up -d --build
docker compose ps
```

La démo est disponible sur [localhost:8003/demo](http://127.0.0.1:8003/demo).
Si le port est occupé, définis `MS_IA_FRAUDE_PORT` pour le port sur le Mac.
Dans le réseau Compose, les services utilisent `postgres-fraude:5432`
et `kafka:9092`. La base et le topic sont initialisés au démarrage.
Le DPI, le consentement, les tarifs et l’INPE restent simulés.

Depuis une base neuve, envoie la séquence fictive **A → G → rejeu de A** :

```bash
docker compose exec ms-ia-fraude python ms-ia-fraude/publier_fse_demo.py
docker compose logs ms-ia-fraude-kafka
docker compose exec postgres-fraude psql -U fraude -d db_ia_fraude -c \
  "SELECT fse_id, resultat::jsonb ->> 'statut' AS statut FROM soumission WHERE session = 'kafka.fse.validee' ORDER BY fse_id;"
```

Le consommateur journalise deux analyses et un rejeu. La requête affiche
deux lignes, A avec `OK` et G avec `ALERTE`. Utilise `docker compose down`
pour arrêter la démo avec conservation des volumes.

### Test automatique Kafka et PostgreSQL

Depuis la racine, utilise un projet Compose neuf pour partir avec un
historique vide. Le test fonctionne avec le worker seul, sans ouvrir la démo.
Choisis un nouveau nom de projet pour refaire l’essai à partir de zéro.

```bash
docker compose -p shn-fraude-tests up -d --build --wait ms-ia-fraude-kafka
docker compose -p shn-fraude-tests exec -T ms-ia-fraude-kafka \
  python ms-ia-fraude/publier_fse_demo.py --complet
docker compose -p shn-fraude-tests logs ms-ia-fraude-kafka
```

Le producteur de test remplace temporairement celui du lot 4. Il publie
**A → C → E → F → G → I → rejeu de A** et vérifie les résultats dans PostgreSQL
par identifiant d’événement. C et I signalent une double facturation liée à A.
Pour I, les deux praticiens figurent dans le dossier de la même consultation et
leurs INPE sont valides. L’alerte porte sur l’acte facturé deux fois pour cette consultation.
F doit compter exactement A, E et F sur sept jours, avec un seuil fictif de deux.
Le dernier message reprend le même identifiant d’événement qu’A. Le worker
doit journaliser `rejeu reconnu : OK`.

## Démo locale

Depuis la racine du dépôt :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r ms-ia-fraude/requirements.txt
.venv/bin/python -m uvicorn main:app --app-dir ms-ia-fraude --port 8003
```

Ouvre [l’écran de démo](http://127.0.0.1:8003/demo). Chaque feuille est
comparée au même dossier patient simulé. La liste des contrôles distingue
patient, praticien, validité de l’INPE à la date des soins, date, actes, montant, base TNR, double facturation et fréquence.
Les boutons **FSE cohérente** et **Acte fantôme** soumettent directement A et B
dans la session en cours. A retrouve sa consultation. B facture des soins
à une date pour laquelle le dossier simulé ne contient aucune consultation correspondante.

- **FSE A**, puis **FSE C** pour détecter le même acte facturé deux fois.
- **FSE A**, puis **FSE I** pour détecter le même acte facturé par deux praticiens de la même consultation.
- **FSE B** pour vérifier une date sans consultation correspondante.
- **FSE D** pour vérifier un écart de montant avec le tarif fictif G1.
- **FSE G** pour vérifier une consultation du 25 novembre avec un INPE fictif
  valide jusqu’au 23 novembre inclus. L’INPE du praticien concorde avec le DPI,
  et le contrôle de sa période de validité produit une alerte.
- **FSE H** correspond à un refus d’accès pour l’audit. L’API et Kafka
  vérifient cet accord fictif avant d’interroger le DPI. En cas de refus
  ou d’accord inconnu, le contrôle clinique est marqué non effectué.
- **FSE A**, **FSE E**, puis **FSE F** pour compter trois consultations
  différentes pour le même patient, praticien et acte. La fenêtre glissante
  de sept jours inclut la date des soins de la FSE analysée. Le seuil fictif
  de deux consultations s’applique aux feuilles déjà vues dans la session
  et au dossier en cours. Un rejeu ou un doublon ne compte pas une seconde fois.

L’historique SQLite appartient à la session de démo. Un rechargement de page
ouvre une nouvelle session. Renvoyer une feuille identique dans la même
session reprend les contrôles enregistrés et recalcule la fréquence
à partir des feuilles déjà soumises. Les paramètres `session_demo` et
`inclure_trace` sont réservés aux données fictives du prototype.

Pour examiner directement la requête et la réponse, ouvre [Swagger UI](http://127.0.0.1:8003/docs). Dans
`POST /api/v1/fraude/analyze`, clique sur **Try it out**, garde le JSON
d’exemple et sélectionne un scénario dans `scenario_dpi`.

| Scénario DPI | Résultat avec la FSE d’exemple |
| --- | --- |
| `consultation_trouvee` | `OK` |
| `consultation_absente` | `ALERTE` |
| `dpi_indisponible` | `CONTROLE_NON_EFFECTUE` |

Le prototype répond avec `fse_id`, `statut`, `motif` et le détail des contrôles. Les champs de
score et de recommandation figurant dans le contrat JSON décrivent la
réponse cible après intégration du scoring.

## Raccordement HTTP au consentement et au DPI

`USE_MOCK_EXTERNAL=true` est le mode par défaut de l’API et du worker.
Pour essayer les adaptateurs HTTP, passe à `USE_MOCK_EXTERNAL=false` et
configure `FRAUDE_G5_BASE_URL` et `FRAUDE_G4_BASE_URL` avec les adresses
de base joignables depuis le runtime, sans la route indiquée ci-dessous.
Si les services exigent un jeton Bearer, configure séparément
`FRAUDE_G5_TOKEN` et `FRAUDE_G4_TOKEN`.

| Service | Requête | Réponse attendue |
| --- | --- | --- |
| G5 Consentement | `GET /fhir/v1/exchange/consent/{ins}` | Proposition à valider avec G5 : le booléen `fraudAuditAllowed` autorise ou refuse l’accès au DPI pour l’audit FSE. |
| G4 / S4 Consultation | `GET /fhir/Encounter?patient={ins}` et `GET /fhir/Patient/{ins}` si nécessaire | Le DPI v2 renvoie les consultations et référence le patient par son identifiant FHIR. Les actes documentés dans `Procedure` utilisent SNOMED. La comparaison avec la NGAP attend une correspondance de codes validée. |
| G4 / S4 Pharmacie | `GET /fhir/Patient/{ins}/$everything` | Le contrôle cherche le `MedicationDispense` par son identifiant. La v2 le montre dans son exemple de Bundle. Vérifier sa présence sur l’endpoint d’audit déployé avec G4. |

Le DPI est interrogé uniquement si G5 répond avec le booléen d’audit `true`.
Une réponse contenant uniquement `aiTrainingAllowed`, une indisponibilité ou
un champ d’audit absent laisse le contrôle clinique non effectué.
Pour une consultation, une recherche vide confirmée peut déclencher une alerte d’acte fantôme.
Une recherche incomplète ou une réponse illisible du DPI donne un contrôle non effectué.

Le mode HTTP désactive la page, les paramètres et le producteur de démo.
Les sessions Kafka de pharmacie sont `kafka.fse.validee.pharmacie`
et `kafka.fse.validee.pharmacie.reel`, selon le mode. Les consultations
gardent leurs sessions et règles dédiées. Les référentiels tarifaire et INPE
distants restent à raccorder.

Les tests exercent ces contrats avec des réponses HTTP fictives. La forme
du consentement, le Bundle et les modalités d’authentification restent
à valider avec G5 et G4 avant le raccordement de leurs services.

## Tests

```bash
.venv/bin/python -m pip install -r ms-ia-fraude/requirements-dev.txt
.venv/bin/python -B -m unittest discover -s ms-ia-fraude -v
```

## Essai Kafka local

Le worker accepte le format plat publié par le lot 4. Il lit `type`,
`version`, `event_id`, `occurred_at` et `type_fse`, avec les champs
de facturation à la racine. Le [JSON publié dans le dépôt d’équipe](https://github.com/alaaaa-ae/Smart-Health-Nation-Microservices/blob/main/doc/payloads/g1-fse-validee-event.json)
illustre aussi les champs `ins` et `dispensation_id`. Sur un événement
historique où ils sont absents, le contrôle clinique enregistre
`CONTROLE_NON_EFFECTUE`.

Le worker transmet `inpe`, `date_soins` et `montant_total` au scoreur sous
les noms `inpe_praticien`, `date_soin` et `montant_total_facture`.
`base_tnr` et `actes_ngap` sont repris de l’événement. Le score est
enregistré dans `scoring` si les données nécessaires sont disponibles.
Les événements historiques restent traités par les règles disponibles.
En local, le gateway envoie `POST /api/v1/fraude/analyze` vers
`http://localhost:8003/api/v1/fraud/analyze`. Configure
`FRAUDE_SERVICE_URI` si le gateway tourne sur un autre réseau.

Pour une FSE `PHARMACY`, la règle compare le patient, le statut de
délivrance, la date locale de remise portée par le DPI et l’INPE du
pharmacien si le DPI fournit une référence `Practitioner/INPE-…`.
Deux références FSE distinctes pour la même dispensation confirmée
déclenchent une alerte avec la référence de la première feuille.
Un rejeu du même événement reprend le résultat existant. Une dispensation
introuvable ou une recherche inaccessible entraîne un contrôle non effectué.
La v2 montre un `performer` de type `Organization` sur le cas fictif.
Dans ce cas, le contrôle de concordance de l’INPE reste non vérifié.
Les tarifs, la base TNR et les quantités demandent des données de facturation
supplémentaires. Une dispensation confirmée seule laisse le verdict global
à `CONTROLE_NON_EFFECTUE`.

L’enveloppe avec `event_type`, `schema_version` et `payload` documentée
dans [`g1-ms-facturation-amo.json`](../doc/payloads/g1-ms-facturation-amo.json)
reste utilisable pour les scénarios de consultation de la démo.
Le worker réutilise les contrôles du prototype avec les référentiels fictifs
du DPI, du consentement d’accès, du tarif et de l’INPE. Il confirme l’offset après l’écriture du résultat. Par défaut, le stockage
local utilise `.kafka-fraude.sqlite3`. Pour utiliser PostgreSQL, configure
`FRAUDE_DATABASE_URL` comme indiqué ci-dessous. Un rejeu
avec le même identifiant et la même FSE reprend le résultat enregistré.

Depuis la racine, avec un broker local joignable sur `127.0.0.1:9092`
et le topic `fse.validee` créé :

```bash
.venv/bin/python -m pip install -r ms-ia-fraude/requirements-kafka.txt
.venv/bin/python ms-ia-fraude/kafka_worker.py
```

Dans un autre terminal, publie les trois livraisons de test :

```bash
.venv/bin/python ms-ia-fraude/publier_fse_demo.py
```

Le worker affiche un résultat `OK` pour A, une `ALERTE` pour G,
puis reconnaît le rejeu d’A. Les variables `KAFKA_BOOTSTRAP_SERVERS`,
`KAFKA_GROUP_ID` et `FRAUDE_KAFKA_DB` permettent d’isoler un essai.
Pour rejouer ce test depuis zéro, utilise un broker ou un topic vierge,
un nouveau groupe de test et un nouveau fichier SQLite.

Un message invalide arrête le worker avant confirmation de son offset.
Il faut alors traiter le message bloquant avant de relancer la consommation.

## Stockage PostgreSQL

L’API et le consommateur Kafka utilisent `db_ia_fraude` quand la variable
`FRAUDE_DATABASE_URL` est définie. Initialiser le schéma une fois sur la
base de développement PostgreSQL, depuis la racine du dépôt :

```bash
.venv/bin/python -m pip install -r ms-ia-fraude/requirements-postgres.txt
createdb -h localhost db_ia_fraude
export FRAUDE_DATABASE_URL='postgresql://localhost:5432/db_ia_fraude'
psql -X -v ON_ERROR_STOP=1 --single-transaction "$FRAUDE_DATABASE_URL" -f ms-ia-fraude/schema_historique.sql
```

Adapter l’hôte et le compte à l’environnement de l’équipe. Lancer le worker
et, si souhaité, l’API avec cette variable dans leur environnement. Le
schéma contient les analyses, les identifiants d’événements, les actes
facturés et l’index du contrôle de fréquence. Les essais SQLite déjà
effectués restent dans leurs fichiers locaux.

Sur une base vierge, après le scénario Kafka **A → G → rejeu de A**,
cette requête retourne deux lignes, A avec `OK` et G avec `ALERTE` :

```sql
SELECT fse_id, resultat::jsonb ->> 'statut' AS statut
FROM soumission
WHERE session = 'kafka.fse.validee'
ORDER BY fse_id;
```

Les tests d’intégration PostgreSQL utilisent une base de test séparée
initialisée avec le même schéma. Définir `FRAUDE_TEST_DATABASE_URL` avec
son URL, puis lancer les tests habituels.

## Revue AMO et retour de paiement

En mode réel (`USE_MOCK_EXTERNAL=false`), le worker oriente les événements
plats `fse.validee`. Un score inférieur à 0,40 avec une part AMO liquidée
alimente `paiement.ordonne`. À partir de 0,40, le worker crée un dossier
`PENDING_REVIEW` et publie `fraude.alerte`. Un score ou un montant
manquant envoie également la FSE en revue. Une approbation exige que
`part_amo_remboursee` soit disponible dans le dossier. La relivraison
d'une même FSE réutilise son orientation.

- `GET /api/v1/fraud/cases` liste les dossiers en attente. Les paramètres
  `statut`, `limit` et `offset` permettent de consulter les autres états.
- `POST /api/v1/fraud/cases/{id}/decision` accepte
  `{"decision":"APPROVED","justification":"Motif de la décision"}` ou
  `REJECTED`. La justification est obligatoire. Le JWT signé doit porter
  le rôle `AGENT_AMO` et le claim `uid`, enregistré avec la décision.
- Le worker relaie les événements après leur enregistrement dans
  l'outbox. En cas d'échec Kafka, il réessaie avec le même identifiant
  d'événement et la même référence de paiement. Garder le worker démarré
  pour publier les décisions prises via l'API.

## Enregistrement dans Eureka

La configuration locale de [découverte Docker Compose](../docker-compose.discovery.yml)
connecte l’API et le gateway au même registre et annonce `ms-ia-fraude:8003`
sur leur réseau partagé. Depuis la racine du dépôt :

```bash
MS_IA_FRAUDE_PORT=18013 docker compose --env-file .env.example \
  -f docker-compose.yml -f docker-compose.discovery.yml \
  -p shn-discovery up -d --build api-gateway ms-ia-fraude
```

Le tableau de bord Eureka est sur [localhost:18761](http://localhost:18761/).
Le [contrôle de santé du gateway](http://localhost:18080/actuator/health/services)
résout le service fraude via Eureka. Les appels métier utilisent le JWT G1.

Pour une exécution hors de cette configuration, D