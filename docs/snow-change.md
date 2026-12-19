# Sous-projet `wasevo.change` — ServiceNow et rapport HTML des workflows AWX / ServiceNow and the HTML report of the AWX workflows

> **FR** — Étude, à reprendre en 2027. Rien n'est encore écrit. Le but : qu'un workflow AWX de WAS-Evolution passe automatiquement son changement ServiceNow en implémentation, puis, s'il réussit, envoie un rapport HTML des actions réussies, clôture le changement avec ce rapport et le diffuse par mail à une liste de diffusion.
>
> **EN** — A study, to be taken up in 2027. Nothing is written yet. The English summary is at the end.

Rédigé le 19 décembre 2026.

---

## 1. Ce que le sous-projet doit faire

| # | Quand | Quoi |
|---|---|---|
| 1 | Au lancement d'un workflow | Le changement ServiceNow (`CHG…`) saisi dans le formulaire passe en **Implement**, avec une work note « Début d'implémentation » : nom du workflow, numéro du job AWX, compte qui l'a lancé, heure. |
| 2 | Le workflow se termine avec succès | Un **rapport HTML** des actions réussies est construit : un job du workflow par section, une ligne par action, `OK` écrit en vert. |
| 3 | Juste après | Le changement est **clôturé** automatiquement (`close_code` réussi, `close_notes`), avec le rapport HTML **joint au ticket**. |
| 4 | Juste après | Le même rapport HTML part **par mail** à une liste de diffusion. |

**Règle : on n'envoie jamais un échec.** Un workflow en échec n'envoie rien : pas de mail, pas de work note d'échec, pas de clôture. Le changement reste en *Implement* et l'équipe le traite à la main dans ServiceNow. Il n'existe donc aucun lien « échec » vers le sous-projet, et le rapport ne contient que des actions réussies.

---

## 2. Pourquoi un sous-projet séparé

- C'est une **collection à part, `wasevo.change`**, dans le même dépôt (`ansible_collections/wasevo/change/`), avec son README, son CHANGELOG et ses tests CI.
- Elle ne dépend pas de `wasevo.websphere` et ne sait rien de WebSphere. Ses seules entrées sont un numéro de changement et le workflow AWX en cours. Elle pourra donc envelopper n'importe quel workflow, y compris un futur workflow qui n'aurait rien à voir avec WAS.
- **Chaque étape est rejouable seule** (même règle que le reste du projet) : un playbook = un job template AWX. Une clôture ratée se rejoue sans relancer le workflow WAS.

### Contenu prévu

```
ansible_collections/wasevo/change/
  galaxy.yml  README.md  CHANGELOG.md
  playbooks/
    change_begin.yml          1. vérifie le CHG, le passe en Implement, work note
    change_close.yml          3. construit le rapport, le joint, clôture le CHG
    change_mail.yml           4. construit le rapport, l'envoie à la liste de diffusion
  roles/
    snow_api/                 appels ServiceNow (lecture, PATCH, pièce jointe), par ansible.builtin.uri
    workflow_report/          lecture du workflow par l'API AWX + rendu HTML (templates/report.html.j2)
  plugins/filter/             mise en forme des événements AWX en lignes de rapport
ci/awx/apply-change.sh        branche le sous-projet sur les workflows AWX (§ 5)
ci/test-snow-change.py        simulation CI : faux ServiceNow, faux AWX, faux SMTP (§ 8)
```

`change_close` et `change_mail` construisent chacun le rapport avec le même rôle. Le rendu est déterministe, puisqu'il vient de l'API AWX, et chacun reste rejouable sans dépendre des artifacts de l'autre.

---

## 3. ServiceNow : ce que l'API permet

### Vérifié dans la documentation officielle (API Change Management, `sn_chg_rest`)

- Les points d'accès sont `/api/sn_chg_rest/change` et `/api/sn_chg_rest/change/{sys_id}` : lecture, recherche `sysparm_query`, `PATCH` pour changer l'état et les champs.
- Rôles demandés : **itil** ou **change_manager** pour `PATCH`/`POST`, et `sn_change_read` suffit en lecture.
- L'état suit le **modèle de changement** de l'instance. Valeurs confirmées par les exemples : New = `-5`, Closed = `3`.
- La clôture passe par `close_code` (exemple : `successful`) et `close_notes`.
- `work_notes` est une chaîne de **4000 caractères au plus**.

### À vérifier sur l'instance du client

| Point | Pourquoi |
|---|---|
| Codes d'état Scheduled, **Implement** (souvent `-1`), **Review** (souvent `0`) | Chaque instance peut les modifier. Ils sont lus dans `sys_choice` (`name=change_request^element=state`) au premier nœud et comparés aux variables. |
| Transitions permises | Le modèle standard impose Scheduled → Implement → Review → Closed, sans saut d'étape. La clôture fait donc deux `PATCH`. |
| Champs obligatoires à la clôture | `close_code`, `close_notes`, et éventuellement des champs propres au client. |
| Tâches de changement (`change_task`) ouvertes | Elles peuvent bloquer la clôture. Faut-il les fermer aussi ? |
| API Table `/api/now/table/change_request?sysparm_query=number=CHG…` | Elle retrouve le `sys_id` à partir du numéro. C'est l'API standard, mais elle n'a pas été relue dans la doc. |
| API Attachment `POST /api/now/attachment/file?table_name=change_request&table_sys_id=…&file_name=rapport.html` | Elle joint le rapport HTML. API standard, non relue. |
| HTML dans les work notes (`[code]…[/code]`) | Ça dépend d'une propriété de l'instance. Le rapport passe donc par une **pièce jointe** et `close_notes` reste en texte. |
| Fenêtre planifiée (`start_date`/`end_date`) | Faut-il refuser un workflow lancé hors de la fenêtre du changement ? |

**Choix technique : `ansible.builtin.uri`, pas la collection `servicenow.itsm`.** Il n'y a ainsi aucune collection de plus à embarquer dans le runner hors ligne, et chaque appel est visible et testable contre un faux ServiceNow. Le choix reste ouvert si le client fournit déjà `servicenow.itsm` dans son Execution Environment.

---

## 4. Le mail HTML

- **Une notification AWX ne sait pas envoyer de HTML.** C'est vérifié dans le code source d'AWX : le backend email construit un `EmailMessage(subject, body, …)` en texte brut, sans partie HTML. Une balise y serait envoyée telle quelle.
- Le mail part donc du job `change_mail` avec **`community.general.mail`** (`subtype: html`). Cette collection est déjà dans `collections/requirements.yml` et dans le bundle hors ligne (10.7.9).
- La liste de diffusion, l'expéditeur et le relais SMTP sont des **variables de l'inventaire** (`group_vars`), jamais écrites dans le code. Le formulaire peut remplacer la liste pour un lancement.
- Rendu : HTML avec styles en ligne (les clients mail ignorent `<style>`), un tableau par job, `OK` en vert (`#1e7e34`). Le numéro du changement, le workflow, le lanceur, le début, la fin et la durée figurent en tête.

Exemple de rendu :

| Job | Action | Hôte | Résultat |
|---|---|---|---|
| WAS AIX - JVM stop | Arrêt du node agent | srv01 | <span style="color:#1e7e34">**OK**</span> |
| WAS AIX - JVM stop | Arrêt des JVM du lot 1 | srv01 | <span style="color:#1e7e34">**OK**</span> |
| WAS AIX - Fix pack | Mise à jour WAS 9.0.5.x | srv01 | <span style="color:#1e7e34">**OK**</span> |
| WAS AIX - JVM start | Démarrage des JVM, open for e-business | srv01 | <span style="color:#1e7e34">**OK**</span> |

---

## 5. Brancher le sous-projet sur chaque workflow AWX

### Le principe : un script qui enveloppe, plutôt qu'une modification de chaque workflow

Les workflows sont déclarés par les scripts `ci/awx/apply-*.sh`, qui recréent leurs nœuds à chaque passage. Un nouveau script, **`ci/awx/apply-change.sh`**, passe **après eux**. `apply-all.sh` le lance en dernière étape. Pour chaque workflow du projet, il :

1. crée ou met à jour les trois job templates `Change - Begin`, `Change - Close` et `Change - Mail` ;
2. ajoute au formulaire du workflow la question obligatoire **« Numéro de changement »** (`change_number`), sans toucher aux autres questions ;
3. ajoute **devant** les nœuds racines un nœud `Change - Begin`, relié à chacun par un lien **succès** ;
4. ajoute **derrière** les nœuds feuilles un nœud `Change - Close`, relié par des liens **succès**, avec `all_parents_must_converge: true` : il ne part que si **toutes** les branches ont réussi ;
5. relie `Change - Close` → `Change - Mail` par un lien **succès**.

```
[Change - Begin] ─succès─▶ [nœuds existants du workflow] ─succès─▶ [Change - Close] ─succès─▶ [Change - Mail]
       │                              │
       └ échec : arrêt, rien envoyé   └ échec : arrêt, rien envoyé, le CHG reste en Implement
```

- Une feuille qui n'est atteinte que par un lien **échec** ou **toujours** (une branche de retour arrière, par exemple) n'est **pas** reliée à la clôture. Seules les feuilles du chemin nominal comptent.
- Un **nouveau workflow** est couvert sans toucher à son script : il suffit de relancer `apply-all.sh` ou `apply-change.sh`.
- Les workflows en lecture seule (découverte d'inventaire, audit d'incident, inventaire des certificats) n'ont pas forcément de changement. Ils sont exclus par une liste, `CHANGE_SKIP_WORKFLOWS`. Le comportement par défaut reste « chaque workflow ».
- Le script est rejouable : il retrouve ses nœuds par leur job template et ne les ajoute jamais deux fois.

### Ce que fait chaque nœud

| Nœud | Entrées | Actions | S'arrête si |
|---|---|---|---|
| `Change - Begin` | `change_number` (formulaire), credential ServiceNow | Contrôle `^CHG[0-9]+$`, lecture du CHG, contrôle des codes d'état dans `sys_choice`, `PATCH` → Implement, work note « Début d'implémentation ». Si le CHG est **déjà** en Implement (relance après un échec), il accepte et ajoute une nouvelle work note. | numéro invalide, CHG introuvable, état non permis, pas de droits. **Avant toute action sur WAS.** |
| *nœuds du workflow* | inchangés | inchangés | inchangé |
| `Change - Close` | `awx_workflow_job_id` (fourni par AWX à tout job lancé par un workflow), credential AWX, credential ServiceNow | Lit tous les jobs du workflow par l'API AWX, construit le rapport, le joint au CHG, puis `PATCH` → Review → Closed avec `close_code` et `close_notes` (résumé en texte, lien vers le workflow AWX) | une erreur de l'API (rien n'est clôturé à moitié : la pièce jointe d'abord, l'état ensuite) |
| `Change - Mail` | idem + variables mail | Construit le même rapport, l'envoie à la liste de diffusion | refus du relais SMTP |

### D'où vient le contenu du rapport

1. **Automatiquement, sans modifier les playbooks actuels.** L'API AWX donne `/api/v2/workflow_jobs/{id}/workflow_nodes/`, c'est-à-dire chaque job, son nom et son statut. Elle donne aussi `/api/v2/jobs/{id}/job_events/?event=runner_on_ok` : chaque tâche réussie, avec son hôte et l'indication « changed ». Le rapport garde les **tâches qui ont changé quelque chose** et les tâches nommées par un préfixe convenu. Les vérifications et les lectures n'y figurent pas, pour qu'il reste lisible.
2. **En option, des lignes métier précises.** Un playbook peut publier `set_stats: {data: {change_report: [{action: "Arrêt des JVM du lot 1", host: …}]}}`. AWX transmet les artifacts des nœuds précédents aux suivants, donc ces lignes arrivent à `Change - Close` sans configuration. Elles s'ajoutent en tête de leur section, ce qui permet d'enrichir les workflows un par un, plus tard.

### Credentials

- Un **type de credential « ServiceNow »** : URL de l'instance, compte, mot de passe (ou jeton OAuth). Il est injecté en variables d'environnement et n'apparaît jamais dans le journal (`no_log`).
- La **credential AWX standard** (type *Red Hat Ansible Automation Platform*), pour relire les jobs du workflow. Elle injecte `CONTROLLER_HOST`, `CONTROLLER_USERNAME`, etc. Un compte en lecture seule sur le projet suffit.
- Selon la règle du projet, aucun script ne rattache de credential : les templates sont créés avec `ask_credential_on_launch`. **Point à étudier :** un workflow AWX ne demande pas les credentials de ses nœuds au lancement. Il faudra soit rattacher ces deux credentials aux nœuds du sous-projet (une exception à la règle, à décider), soit s'appuyer sur ce que la version d'AWX en place permet de demander au lancement d'un workflow.

### Lancement d'un job seul

Un job template lancé hors workflow ne touche jamais au changement : `Change - Begin` n'est pas dans sa chaîne. Les trois jobs du sous-projet peuvent aussi être lancés seuls. Avec `awx_workflow_job_id` saisi à la main, on peut par exemple rejouer une clôture.

---

## 6. Variables prévues

| Variable | Où | Rôle |
|---|---|---|
| `change_number` | formulaire du workflow | le `CHG…` à traiter |
| `change_snow_url` | credential ServiceNow | instance ServiceNow |
| `change_state_scheduled`, `change_state_implement`, `change_state_review`, `change_state_closed` | `group_vars` | codes d'état de l'instance, contrôlés dans `sys_choice` |
| `change_begin_states` | `group_vars` | états de départ acceptés (Scheduled, Implement) |
| `change_close_code`, `change_close_notes_template` | `group_vars` | valeurs de clôture |
| `change_mail_to`, `change_mail_from`, `change_mail_subject_template` | `group_vars`, `change_mail_to` remplaçable au formulaire | la liste de diffusion et l'expéditeur |
| `change_smtp_host`, `change_smtp_port`, `change_smtp_secure` | `group_vars` | le relais SMTP |
| `change_report_task_prefix` | `group_vars` | le préfixe des tâches retenues dans le rapport |
| `CHANGE_SKIP_WORKFLOWS` | environnement de `apply-change.sh` | les workflows non enveloppés |

Aucune valeur propre au client (URL, adresses, codes d'environnement, noms de machines) n'est écrite dans le code.

---

## 7. Prérequis pour commencer

### À obtenir du client ou de l'équipe ServiceNow

1. **L'instance ServiceNow** : URL, version (Washington, Xanadu, Yokohama…), et une instance de **test ou de dev** sur laquelle on peut créer et clôturer des changements.
2. **Un compte technique** avec le rôle **itil** (ou change_manager) et le droit d'écrire des pièces jointes sur `change_request`. Le mode d'authentification : basique ou OAuth.
3. **Le modèle de changement** utilisé : les codes d'état, les transitions permises et les champs obligatoires à la clôture. Une capture de `sys_choice` pour `change_request.state` et `close_code` suffit.
4. **L'état du CHG au lancement** du workflow : Scheduled, approuvé ? Et la règle sur la fenêtre planifiée.
5. **Les tâches de changement** : faut-il les clôturer aussi ?
6. Si le client a des **règles métier** (business rules) qui bloquent une mise à jour par API, la liste des exceptions.

### À obtenir de l'équipe réseau et messagerie

7. Un **flux HTTPS** du runner AWX (Docker Swarm hors ligne) vers l'instance ServiceNow, en direct ou par un proxy (à préciser : rappel, l'API AWX elle-même ne passe pas par le proxy du site).
8. Un **relais SMTP** joignable depuis le runner (hôte, port, TLS ou non, authentification ou non) et une adresse d'expéditeur autorisée.
9. La **liste de diffusion** destinataire, par environnement si elle diffère (dev, val, preprod, prod).
10. Un flux du runner vers l'**API AWX** elle-même, pour relire les jobs du workflow.

### Côté AWX

11. La **version d'AWX** de chaque instance (`exp`, `fab`, `tst`). Elle fixe ce qu'un workflow peut demander au lancement (credentials, § 5) et confirme `all_parents_must_converge`.
12. Un **compte AWX en lecture seule** sur le projet, pour la relecture des jobs.
13. La décision sur les **credentials** des nœuds du sous-projet : rattachés, ou demandés au lancement (§ 5).
14. La liste des **workflows exclus** (`CHANGE_SKIP_WORKFLOWS`).

### Déjà en place dans le projet

- `community.general` (pour `mail`) dans les requirements et le bundle hors ligne, ansible-core 2.15, Python 3 sur le runner.
- Les scripts `ci/awx/apply-*.sh` et leur outillage (API, formulaires JSON, `apply-all.sh`), réutilisés par `apply-change.sh`.

---

## 8. Tests CI (simulation, rien n'est appelé pour de vrai)

Comme le reste du projet, la CI prouve le comportement **sans rien installer ni appeler**.

- **Faux ServiceNow** (petit serveur HTTP Python) : il tient un CHG, applique le modèle d'états (refuse un saut d'état), enregistre les work notes et les pièces jointes. Les tests vérifient la séquence `Implement` → `Review` → `Closed`, le refus d'un numéro invalide ou d'un état non permis, et la relance d'un CHG déjà en Implement.
- **Faux AWX** : il sert un workflow job, ses nœuds et les événements de ses jobs. Les tests vérifient le contenu du rapport : seulement les tâches retenues, les lignes `set_stats` en tête, rien d'un job non réussi.
- **Faux SMTP** (serveur socket Python) : il reçoit le mail. Les tests vérifient le type `text/html`, les destinataires, le sujet, et la présence du `OK` en vert.
- **`apply-change.sh` contre un faux AWX** : les nœuds sont ajoutés devant et derrière, le chemin d'échec n'est pas relié, un workflow exclu reste intact, et un deuxième passage ne change rien.

---

## 9. Étapes proposées pour 2027

| Étape | Contenu | Il faut |
|---|---|---|
| 0 | Recueil des prérequis du § 7, lecture de `sys_choice` sur l'instance de test | prérequis 1 à 6 |
| 1 | Collection `wasevo.change` et `change_begin`, avec le faux ServiceNow en CI | 1 à 4 |
| 2 | Rôle `workflow_report` : lecture AWX et rendu HTML, avec le faux AWX en CI | 10 à 12 |
| 3 | `change_close` : pièce jointe et clôture | 2, 3, 5 |
| 4 | `change_mail` avec le faux SMTP en CI | 8, 9 |
| 5 | `apply-change.sh` et son étape dans `apply-all.sh`, README FR/EN | 11, 13, 14 |
| 6 | Essai sur l'instance de test avec un workflow réel (arrêt et démarrage des JVM), puis mise en service | tout |

---

## 10. Risques

| Risque | Parade |
|---|---|
| Le modèle d'états du client diffère du standard | Les codes sont des variables, contrôlés dans `sys_choice` avant toute action. |
| La clôture échoue après un workflow WAS réussi | Le CHG reste en Implement, le job `Change - Close` se rejoue seul, et rien n'est rejoué côté WAS. |
| Un rapport trop long (gros workflow) | Seules les tâches qui ont changé quelque chose sont retenues, avec un regroupement par job et par hôte. La pièce jointe n'a pas la limite de 4000 caractères des work notes. |
| Un mail bloqué par la messagerie (HTML, taille) | Styles en ligne, aucune image externe, taille surveillée en CI. |
| Des credentials non demandables au lancement d'un workflow | Une décision à prendre au § 5 et au prérequis 13. |

---

## English summary

**Goal.** A separate collection, `wasevo.change`, kept in this repository, wraps every AWX workflow of the project:

1. At launch, the ServiceNow change typed in the workflow form is moved to **Implement**, with a "start of implementation" work note.
2. If the workflow succeeds, an **HTML report** of the successful actions is built from the AWX API, with `OK` in green. Optional `set_stats` lines from the playbooks enrich it.
3. The change is **closed** (Review → Closed, `close_code`, `close_notes`) with the report attached.
4. The same report is **mailed** to a distribution list.

**A failure sends nothing.** There is no mail and no work note, and the change stays in Implement for the team to handle by hand.

**Wiring.** `ci/awx/apply-change.sh` runs after the other `apply-*.sh` scripts, as the last step of `apply-all.sh`. In every workflow it adds a mandatory *change number* question, a `Change - Begin` node before the root nodes, and a `Change - Close` → `Change - Mail` pair after the success leaves, with all parents required to converge. A new workflow is covered by re-running the script. Read-only workflows are excluded through `CHANGE_SKIP_WORKFLOWS`.

**Technical choices.**
- ServiceNow is called through `ansible.builtin.uri`: Change Management API, Table API and Attachment API.
- The mail is sent with `community.general.mail` (HTML). AWX notifications are plain text only, as checked in the AWX source.
- Every value specific to a site (instance, addresses, state codes, SMTP relay) is a variable.
- The CI simulates ServiceNow, AWX and SMTP. It calls nothing real.

**Prerequisites** (§ 7):
- a ServiceNow test instance, a technical account with the itil role, the change model (state codes, transitions, mandatory closing fields), the state of a change at launch, and the policy on change tasks;
- HTTPS from the AWX runner to ServiceNow and to the AWX API, an SMTP relay, and the distribution list;
- the AWX version, a read-only AWX account, and a decision on how the sub-project nodes get their credentials.
