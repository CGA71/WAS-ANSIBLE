# Sous-projet `wasevo.change` — ServiceNow et rapport HTML des workflows AWX

Synthèse au 28 décembre 2026. L'étude détaillée est dans [snow-change.md](snow-change.md).

## Objectif

Chaque workflow AWX de WAS-Evolution met lui-même à jour son changement ServiceNow. Au lancement, il passe le changement en implémentation. S'il réussit, il le clôture avec un rapport HTML des actions réussies et envoie ce rapport par mail à une liste de diffusion.

**On n'envoie jamais un échec.** Un workflow en échec n'envoie rien : pas de mail, pas de work note d'échec, pas de clôture. Le changement reste en *Implement* et l'équipe le traite à la main dans ServiceNow.

**Où on en est :** l'étude est faite (19 décembre 2026). Aucun code n'est encore écrit. Le développement est prévu pour 2027.

## Fonctionnement

Quatre étapes, dont trois seulement en cas de succès.

| # | Quand | Ce qui se passe |
| --- | --- | --- |
| 1 | Au lancement du workflow | Le changement (`CHG…`) saisi dans le formulaire passe en **Implement**. Une work note « Début d'implémentation » indique le workflow, le numéro du job AWX, le lanceur et l'heure. |
| 2 | Le workflow a réussi | Un **rapport HTML** des actions réussies est construit : une section par job, une ligne par action, `OK` en vert. |
| 3 | Juste après | Le changement est **clôturé** (Review puis Closed, `close_code` réussi, `close_notes`), avec le rapport **joint au ticket**. |
| 4 | Juste après | Le même rapport part **par mail** à la liste de diffusion. |

Un job template lancé seul, hors workflow, ne touche jamais au changement.

## Architecture

Le sous-projet est une collection à part, **`wasevo.change`**, dans le même dépôt (`ansible_collections/wasevo/change/`), avec son README, son CHANGELOG et ses tests CI. Elle ne dépend pas de `wasevo.websphere` et ne sait rien de WebSphere. Elle pourra donc envelopper n'importe quel workflow AWX.

**Chaque étape est rejouable seule** : un playbook = un job template AWX. Une clôture ratée se rejoue sans relancer le workflow WAS.

| Élément | Rôle |
| --- | --- |
| `playbooks/change_begin.yml` | Vérifie le CHG, le passe en Implement, ajoute la work note |
| `playbooks/change_close.yml` | Construit le rapport, le joint au CHG, clôture le CHG |
| `playbooks/change_mail.yml` | Construit le rapport, l'envoie à la liste de diffusion |
| `roles/snow_api/` | Appels ServiceNow : lecture, PATCH, pièce jointe |
| `roles/workflow_report/` | Lecture du workflow par l'API AWX et rendu HTML (`report.html.j2`) |
| `plugins/filter/` | Mise en forme des événements AWX en lignes de rapport |
| `ci/awx/apply-change.sh` | Branche le sous-projet sur les workflows AWX |
| `ci/test-snow-change.py` | Simulation CI : faux ServiceNow, faux AWX, faux SMTP |

`change_close` et `change_mail` construisent chacun le rapport avec le même rôle. Le rendu est déterministe, car il vient de l'API AWX, et chacun reste rejouable sans dépendre de l'autre.

## Branchement dans AWX

Un script, **`ci/awx/apply-change.sh`**, enveloppe chaque workflow existant au lieu de modifier chacun d'eux. Il passe après les autres scripts `apply-*.sh`, en dernière étape de `apply-all.sh`.

```mermaid
flowchart LR
    B["Change - Begin<br/>CHG → Implement<br/>work note de début"] -- succès --> W["Workflow existant<br/>jobs WAS inchangés<br/>toutes les branches"]
    W -- succès --> C["Change - Close<br/>rapport HTML joint<br/>Review → Closed"]
    C -- succès --> M["Change - Mail<br/>même rapport HTML<br/>liste de diffusion"]
    B -- échec --> S1["Arrêt avant WAS<br/>CHG invalide ou état non permis"]
    W -- échec --> S2["Arrêt, rien envoyé<br/>CHG reste en Implement"]
```

`Change - Close` porte `all_parents_must_converge: true` : il ne part que si toutes les branches du workflow ont réussi.

Pour chaque workflow, le script :

1. crée ou met à jour les job templates `Change - Begin`, `Change - Close` et `Change - Mail` ;
2. ajoute au formulaire la question obligatoire « Numéro de changement » (`change_number`), sans toucher aux autres ;
3. place `Change - Begin` devant les nœuds racines, relié par des liens succès ;
4. place `Change - Close` derrière les feuilles du chemin nominal, puis `Change - Mail` derrière lui.

Une feuille atteinte seulement par un lien échec ou toujours (un retour arrière, par exemple) n'est pas reliée à la clôture. Les workflows en lecture seule (découverte d'inventaire, audit d'incident, inventaire des certificats) peuvent être exclus par `CHANGE_SKIP_WORKFLOWS`. Un nouveau workflow est couvert en relançant le script, qui est rejouable : il retrouve ses nœuds et ne les ajoute jamais deux fois.

## Le rapport et le mail HTML

Le rapport se construit sans modifier les playbooks actuels. Les playbooks peuvent l'enrichir plus tard, un par un.

- **Automatiquement, par l'API AWX.** `/api/v2/workflow_jobs/{id}/workflow_nodes/` donne chaque job, son nom et son statut. `/api/v2/jobs/{id}/job_events/?event=runner_on_ok` donne chaque tâche réussie, avec son hôte. Le rapport garde les tâches qui ont changé quelque chose et celles nommées par un préfixe convenu. Les vérifications et les lectures n'y figurent pas.
- **En option, des lignes métier.** Un playbook publie `set_stats: {data: {change_report: [{action: "Arrêt des JVM du lot 1", host: …}]}}`. AWX transmet ces artifacts aux nœuds suivants, et les lignes s'ajoutent en tête de leur section.

**Le mail ne peut pas être une notification AWX.** Le backend email d'AWX envoie du texte brut seulement, c'est vérifié dans son code source. Le mail part donc du job `Change - Mail` avec `community.general.mail` (`subtype: html`), déjà dans le bundle hors ligne (10.7.9).

Le rendu utilise des styles en ligne (les clients mail ignorent `<style>`) et un tableau par job, avec `OK` en vert (`#1e7e34`). L'en-tête donne le changement, le workflow, le lanceur, le début, la fin et la durée. Exemple :

| Job | Action | Hôte | Résultat |
| --- | --- | --- | --- |
| WAS AIX - JVM stop | Arrêt du node agent | srv01 | OK |
| WAS AIX - JVM stop | Arrêt des JVM du lot 1 | srv01 | OK |
| WAS AIX - Fix pack | Mise à jour WAS 9.0.5.x | srv01 | OK |
| WAS AIX - JVM start | Démarrage des JVM, open for e-business | srv01 | OK |

## ServiceNow : API et choix techniques

ServiceNow est appelé par **`ansible.builtin.uri`**, pas par la collection `servicenow.itsm`. Rien de plus à embarquer dans le runner hors ligne, et chaque appel est visible et testable contre un faux ServiceNow. Le choix reste ouvert si le client fournit déjà `servicenow.itsm`.

| Appel | Usage | Vérifié |
| --- | --- | --- |
| `/api/sn_chg_rest/change/{sys_id}` (API Change Management) | Lecture et `PATCH` de l'état et des champs | Oui, documentation officielle |
| `/api/now/table/change_request?sysparm_query=number=CHG…` (API Table) | Retrouver le `sys_id` depuis le numéro | Non relu |
| `POST /api/now/attachment/file?table_name=change_request&table_sys_id=…` (API Attachment) | Joindre le rapport HTML | Non relu |
| `sys_choice` (`name=change_request^element=state`) | Contrôler les codes d'état avant toute action | — |

Documentation officielle :

- Rôles : **itil** ou **change_manager** pour écrire, `sn_change_read` pour lire.
- États confirmés : New = `-5`, Closed = `3`. Implement (souvent `-1`) et Review (souvent `0`) restent à lire sur l'instance.
- La clôture passe par `close_code` et `close_notes`.
- `work_notes` est limité à 4000 caractères.

Le modèle standard impose Scheduled → Implement → Review → Closed, sans saut. La clôture fait donc deux `PATCH`. Le rapport va en **pièce jointe** et `close_notes` reste en texte : le HTML dans les work notes dépend d'une propriété de l'instance.

Si le changement est déjà en Implement (relance après un échec), `Change - Begin` l'accepte et ajoute une nouvelle work note. `Change - Close` joint le rapport d'abord et change l'état ensuite, pour ne jamais clôturer à moitié.

## Variables

Aucune valeur propre au client n'est écrite dans le code : URL, adresses, codes d'état, relais SMTP, noms de machines ou d'environnements.

| Variable | Où | Rôle |
| --- | --- | --- |
| `change_number` | Formulaire du workflow | Le `CHG…` à traiter |
| `change_snow_url` | Credential ServiceNow | L'instance ServiceNow |
| `change_state_scheduled`, `change_state_implement`, `change_state_review`, `change_state_closed` | `group_vars` | Codes d'état de l'instance, contrôlés dans `sys_choice` |
| `change_begin_states` | `group_vars` | États de départ acceptés (Scheduled, Implement) |
| `change_close_code`, `change_close_notes_template` | `group_vars` | Valeurs de clôture |
| `change_mail_to`, `change_mail_from`, `change_mail_subject_template` | `group_vars` (`change_mail_to` remplaçable au formulaire) | Liste de diffusion et expéditeur |
| `change_smtp_host`, `change_smtp_port`, `change_smtp_secure` | `group_vars` | Le relais SMTP |
| `change_report_task_prefix` | `group_vars` | Le préfixe des tâches retenues dans le rapport |
| `CHANGE_SKIP_WORKFLOWS` | Environnement de `apply-change.sh` | Les workflows non enveloppés |

## Tests CI

La CI prouve le comportement sans rien installer ni appeler de réel, comme pour le reste du projet. Chaque service est remplacé par un faux.

| Faux service | Ce que les tests vérifient |
| --- | --- |
| ServiceNow (petit serveur HTTP Python) | La séquence Implement → Review → Closed, le refus d'un saut d'état, d'un numéro invalide ou d'un état non permis, la relance d'un CHG déjà en Implement, les work notes et la pièce jointe |
| AWX (workflow, nœuds, événements) | Le contenu du rapport : seulement les tâches retenues, les lignes `set_stats` en tête, rien d'un job non réussi |
| SMTP (serveur socket Python) | Le type `text/html`, les destinataires, le sujet, le `OK` en vert |
| AWX pour `apply-change.sh` | Les nœuds ajoutés devant et derrière, le chemin d'échec non relié, un workflow exclu intact, un deuxième passage qui ne change rien |

## Points ouverts et prérequis

**La décision principale porte sur les credentials.** Un workflow AWX ne demande pas au lancement les credentials de ses nœuds, alors que la règle du projet est qu'aucun script ne rattache de credential. Deux options :

- rattacher les credentials ServiceNow et AWX aux nœuds `Change - *`, une exception à la règle ;
- s'appuyer sur ce que la version d'AWX en place permet de demander au lancement d'un workflow.

Les credentials prévues sont un type « ServiceNow » (URL, compte, mot de passe ou jeton OAuth, en variables d'environnement, jamais dans le journal) et la credential AWX standard (*Red Hat Ansible Automation Platform*) d'un compte en lecture seule.

### À obtenir du client ou de l'équipe ServiceNow

- [ ] L'instance ServiceNow : URL, version, et une instance de test où créer et clôturer des changements
- [ ] Un compte technique avec le rôle itil (ou change_manager), le droit d'écrire des pièces jointes, et le mode d'authentification
- [ ] Le modèle de changement : codes d'état, transitions permises, champs obligatoires à la clôture (une capture de `sys_choice` suffit)
- [ ] L'état attendu du CHG au lancement, et la règle sur la fenêtre planifiée
- [ ] La règle pour les tâches de changement (`change_task`) ouvertes
- [ ] Les règles métier qui bloqueraient une mise à jour par API

### À obtenir des équipes réseau et messagerie

- [ ] Un flux HTTPS du runner AWX (Docker Swarm hors ligne) vers ServiceNow, en direct ou par un proxy
- [ ] Un flux du runner vers l'API AWX elle-même
- [ ] Un relais SMTP joignable depuis le runner et une adresse d'expéditeur autorisée
- [ ] La liste de diffusion, par environnement si elle diffère

### Côté AWX

- [ ] La version d'AWX de chaque instance (`exp`, `fab`, `tst`)
- [ ] Un compte AWX en lecture seule sur le projet
- [ ] La décision sur les credentials des nœuds du sous-projet
- [ ] La liste des workflows exclus (`CHANGE_SKIP_WORKFLOWS`)

Déjà en place : `community.general` dans le bundle hors ligne, ansible-core 2.15, Python 3 sur le runner, et l'outillage des scripts `ci/awx/apply-*.sh`.

## Plan 2027

Les étapes 2 à 6 peuvent être codées et testées en CI sans les prérequis, puisque les codes d'état sont des variables. Seule l'étape 7 attend le client.

1. Recueillir les prérequis et lire `sys_choice` sur l'instance de test.
2. Créer la collection `wasevo.change` et `change_begin`, avec le faux ServiceNow en CI.
3. Écrire le rôle `workflow_report` (lecture AWX et rendu HTML), avec le faux AWX en CI.
4. Écrire `change_close` : pièce jointe puis clôture.
5. Écrire `change_mail`, avec le faux SMTP en CI.
6. Écrire `apply-change.sh`, l'ajouter à `apply-all.sh`, documenter dans le README en français et en anglais.
7. Essayer sur l'instance de test avec un workflow réel (arrêt et démarrage des JVM), puis mettre en service.

## Risques

| Risque | Parade |
| --- | --- |
| Le modèle d'états du client diffère du standard | Les codes sont des variables, contrôlés dans `sys_choice` avant toute action |
| La clôture échoue après un workflow WAS réussi | Le CHG reste en Implement, `Change - Close` se rejoue seul, rien n'est rejoué côté WAS |
| Le rapport est trop long (gros workflow) | Seules les tâches qui ont changé quelque chose sont retenues, regroupées par job et par hôte ; la pièce jointe n'a pas la limite de 4000 caractères |
| Le mail est bloqué par la messagerie | Styles en ligne, aucune image externe, taille surveillée en CI |
| Les credentials ne peuvent pas être demandées au lancement d'un workflow | Décision à prendre (section Points ouverts) |
