# Notification system — système de notifications

**Français** · [English](notification_system.en.md)

Cinq blueprints qui forment un système de notifications complet, avec un seul point d’entrée pour toutes les automatisations. Les formulaires, les messages et la lecture vocale des blueprints sont en anglais ; ce guide cite leurs libellés tels qu’ils apparaissent. Les textes affichés sur les téléphones se traduisent dans les réglages (voir **Textes**).

| Blueprint | Type | Rôle |
|---|---|---|
| [Notifications — Channel sender](../blueprints/script/notification_system/channel_sender.yaml) | script, parallèle | Envoie sur un seul canal (application mobile, ntfy ou e-mail) et renvoie `success` si l’envoi a abouti. |
| [Notifications — Dispatcher](../blueprints/script/notification_system/dispatcher.yaml) | script, parallèle | Point d’entrée : choisit les canaux selon le niveau, écarte les doublons, gère la nuit, la bascule de secours et la lecture vocale. |
| [Notifications — Mobile relay](../blueprints/automation/notification_system/mobile_relay.yaml) | automatisation | Envoie les notifications persistantes de Home Assistant, et ses réparations au choix, au répartiteur. Les efface des téléphones quand elles sont supprimées. |
| [Notifications — Monthly test](../blueprints/automation/notification_system/monthly_test.yaml) | automatisation | Une fois par mois, envoie un message de test sur chaque canal, vérifie les enceintes et annonce ce qui ne fonctionne plus. |
| [Notifications — Text-to-speech](../blueprints/script/notification_system/text_to_speech.yaml) | script, file d’attente | Lit le message sur les enceintes étiquetées, une annonce après l’autre. |

Pourquoi cinq et pas un : un blueprint ne produit qu’un script ou qu’une automatisation. L’envoi sur un canal est un script séparé parce que c’est la seule façon, dans Home Assistant, de savoir qu’un envoi a échoué et de basculer sur un autre canal. La lecture vocale est séparée parce qu’elle fonctionne en file d’attente, alors que le répartiteur traite plusieurs notifications à la fois.

## Installation

1. Importer les blueprints (le test mensuel est facultatif) :
   [Channel sender](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Fchannel_sender.yaml) ·
   [Dispatcher](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Fdispatcher.yaml) ·
   [Mobile relay](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnotification_system%2Fmobile_relay.yaml) ·
   [Monthly test](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnotification_system%2Fmonthly_test.yaml) ·
   [Text-to-speech](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Ftext_to_speech.yaml).
2. Créer deux aides : un **assistant Texte** de longueur maximale 255 pour la mémoire anti-doublon, et, si besoin, une **entrée booléenne** pour couper la lecture vocale.
3. Étiqueter `tts` les lecteurs multimédias qui doivent parler.
4. Créer les scripts et les automatisations, de préférence dans un *package* : l’[exemple complet](../examples/notification_system/package.yaml) contient les aides et les cinq instances. Créer d’abord l’envoi sur un canal et la lecture vocale, puis le répartiteur, qui les désigne, puis le relais et le test mensuel, qui désignent le répartiteur.

L’identifiant du script répartiteur est celui que les automatisations appellent, par exemple `script.notify_dispatch_global`.

## Envoyer une notification

```yaml
action: script.notify_dispatch_global
data:
  title: Water leak
  message: Water detected in the cellar.
  level: critical          # info (défaut), warning, critical, technical ; autre valeur : warning
  target: all              # main (défaut) ou all
  entity_id: binary_sensor.cellar_leak
  tts: false               # true force la lecture vocale
  data:
    snapshot_file: /config/www/snapshots/cellar.jpg
    click: /lovelace/security
```

`data` accepte aussi `icon` (icône ntfy), `actions` (boutons), `priority` (ntfy ; 5 par défaut en `critical`, sinon 3) et `tags` (ntfy), `html` (ajout au corps de l’e-mail), `notif_id` (identifiant de la notification) et `skip_trace` (pas de notification persistante).

## Comportement

**Canaux par niveau** (réglables dans la section **Channels by level**) : `info`, `warning` et `critical` vont à l’application mobile ; `technical` va à ntfy ; `critical` part aussi par e-mail. Un niveau inconnu est traité en `warning` et signalé dans le journal. Les niveaux `warning`, `critical` et `technical` sont inscrits au journal de bord.

**Attente.** Le répartiteur n’attend que le canal qui dit si le message est passé : l’application mobile, à défaut ntfy, à défaut l’e-mail. Les autres canaux du même message sont des copies envoyées en arrière-plan : un serveur SMTP qui ne répond pas ne retarde pas l’automatisation appelante.

**Alertes critiques et ntfy.** L’application mobile de Home Assistant note un envoi refusé dans le journal sans le signaler au script : ce canal passe donc toujours pour réussi. Pour une alerte critique, ajouter `critical` à **Levels sent to ntfy** double l’envoi au lieu de compter sur une bascule. Le réglage **ntfy entity of critical messages** du script d’envoi désigne alors un sujet réservé, auquel l’application ntfy peut donner sa propre sonnerie.

**Application mobile.** Chaque notification crée aussi une notification persistante `sys_disp_…` dans Home Assistant, sauf quand elle vient du relais. Le tag du téléphone est le même identifiant : supprimer la notification dans Home Assistant l’efface du téléphone. Un identifiant fourni sans préfixe reçoit `sys_disp_` une seule fois. La nuit, seuls les niveaux choisis dans **Levels that ring at night** gardent leur son (`critical` par défaut) ; les autres arrivent sans bruit sur iPhone, y compris les messages de la bascule de secours. Android n’applique pas cette règle : le son s’y règle par canal, dans le téléphone. `critical` sonne toujours et perce le mode silencieux (iOS, et Android si le canal y est autorisé).

**Bascule de secours.** Une entité ntfy tout juste devenue indisponible, comme au démarrage de Home Assistant, est attendue au plus 120 secondes après son passage à « indisponible » (réglage **Wait for an ntfy entity that has just become unavailable** du script d’envoi, 0 pour ne pas attendre). Si ntfy échoue, y compris quand son entité est absente ou reste indisponible, le message part sur l’application mobile, titre précédé de « 🚨 FALLBACK NTFY: », sauf si elle le reçoit déjà. L’échec d’un canal est écrit dans le journal ; les autres canaux sont servis.

**Anti-doublon** (section **Duplicate filter**). Un message identique (même niveau, titre et texte) n’est pas renvoyé pendant 5 minutes, même en alternance avec d’autres messages (10 derniers messages retenus). La fenêtre est fixe : une source qui flanche en continu ressort une fois toutes les 5 minutes. Exception : une notification persistante réécrite avec le même texte alors qu’elle est encore affichée, par exemple une erreur de configuration contrôlée toutes les 5 minutes, n’est renvoyée qu’une fois par jour. Une automatisation qui répète le même contrôle obtient la même règle en ajoutant `rewritten: true` et un `notif_id` fixe dans `data`. Un texte modifié part aussitôt, comme une notification fermée puis créée à nouveau. Une mémoire illisible n’empêche jamais un envoi. Un doublon écarté est noté au niveau INFO du journal `notification_system`, et non comme un avertissement : c’est le fonctionnement normal. La fenêtre commence lorsque l’envoi attendu aboutit (voir **Attente**). S’il échoue, un nouvel appel peut retenter le message.

**Liens.** Sans lien explicite (`data.click`), une notification ouvre l’historique de l’entité indiquée, la page des journaux pour `technical`, sinon la page par défaut. ntfy reçoit un lien vers l’application, l’e-mail un lien web.

**Pièces jointes.** `data.snapshot_file` accepte un chemin local (`/config/www/…`, `/local/…`, `www/…`), une URL ou un URI media source. Chaque canal reçoit la forme qui lui convient : URL pour ntfy et l’application mobile, pièce jointe media source pour l’e-mail. Une image distante est citée dans l’e-mail, SMTP ne sachant pas joindre une URL.

**Lecture vocale.** `critical` est toujours lu ; `warning` est lu en journée quand quelqu’un est présent (`zone.home`) ; `tts: true` force la lecture. L’interrupteur de coupure fait taire tous les niveaux, sauf ceux de **Levels read even when muted** (`critical` par défaut). Les annonces passent l’une après l’autre. En `critical`, les enceintes Sonos compatibles AudioClip utilisent le volume configuré pour l’annonce. Les autres utilisent leur volume courant. Sans enceinte étiquetée disponible, rien n’est lu et un avertissement l’indique.

**Relais.** Le niveau est déduit du titre (section **Level deduced from the title**) : 🚨, « Emergency » ou « Failure » → `critical` ; ⚠️, « Alert » et les deux titres de sécurité de Home Assistant (« Login attempt failed » pour une connexion refusée, « Banning IP address » pour une adresse bannie) → `warning` ; 🔧, 📡, 🔴 ou 🟢 → `technical` ; sinon `info`. Les notifications du répartiteur (`sys_disp_`) ne sont jamais relayées, ce qui empêche toute boucle. Deux listes de préfixes complètent : **Prefixes never forwarded** (la notification reste dans Home Assistant ; par exemple `battery_watch_list_` pour la liste de [Battery watch](battery_watch.md)) et **Prefixes dismissed automatically** (elle disparaît dès son apparition, sans jamais atteindre le téléphone). Des titres rédigés dans une autre langue demandent d’adapter les marqueurs.

**Effacement.** **Notification action used for clearing** accepte un groupe de téléphones, par exemple celui de la famille : une alerte fermée dans Home Assistant disparaît alors de tous. Tous les membres du groupe doivent être des téléphones, un autre canal enverrait l’ordre comme un message.

**Réparations** (section **Repairs**). Home Assistant n’annonce ses réparations (intégration à reconnecter, fonction retirée, redémarrage requis…) que dans ses paramètres. Avec un titre dans **Title of the repairs message**, chaque nouvelle réparation envoie la liste de celles qui restent à traiter ; le message ouvre la page des réparations et s’efface quand il n’en reste aucune, qu’elles soient résolues ou ignorées. Au démarrage, seules celles qui viennent d’être créées, par exemple par une mise à jour, sont signalées. Une même liste n’est envoyée qu’une fois par jour. Son niveau vient du titre, comme pour les autres notifications.

**Textes.** La section **Texts shown on the phone** du répartiteur traduit les sous-titres affichés sur iPhone et le début du titre quand ntfy a échoué. **Title of a notification that has none** fait de même dans le relais.

**E-mail.** Le titre et le texte sont affichés tels qu’ils sont écrits, même s’ils contiennent `<`, `>` ou `&`. Pour une mise en page, passer du HTML dans `data.html`.

**Test mensuel** (blueprint **Monthly test**). Le premier mercredi du mois à midi par défaut, chaque téléphone, sujet ntfy et adresse e-mail choisi reçoit un message de test. Choisir pour un téléphone son entité (`notify.my_phone`) et non l’action `notify.mobile_app_…` : seule l’entité signale un envoi refusé. Les enceintes et le moteur vocal sont contrôlés sans rien lire à voix haute. Le résultat passe par le répartiteur, ce qui le teste aussi : `info` quand tout fonctionne, `warning` avec la liste des canaux en panne sinon. Un test manqué parce que Home Assistant était arrêté a lieu la semaine suivante.

## Limites

- Deux appels réellement simultanés du répartiteur peuvent lire la mémoire anti-doublon avant que l’un n’écrive : Home Assistant n’offre pas d’écriture atomique conditionnelle. Le relais, en file d’attente, sérialise le chemin le plus fréquent.
- Le relais ne voit que les notifications créées après son chargement : Home Assistant ne transmet pas aux automatisations celles déjà présentes. Les notifications persistantes ne survivent pas à un redémarrage, et les intégrations recréent les leurs ensuite.
- Les modèles de Home Assistant n’ont pas accès au titre traduit d’une réparation : le message donne l’intégration et l’identifiant de la réparation, rendu lisible.
- Le test mensuel prouve que Home Assistant a remis le message au service d’envoi, pas qu’il s’est affiché : le téléphone peut encore le masquer (notifications coupées, mode concentration). Un téléphone relié en push local est compté comme joint dès que le message lui est confié.
- La durée de lecture estimée espace les annonces critiques. Le volume permanent des enceintes reste inchangé.

## Tests

`tests/test_notification_system.py` crée les trois scripts et les deux automatisations à partir des blueprints publiés, sur Home Assistant (version testée et version minimale, voir le [README](../README.md#développement)), avec les vraies aides, notifications persistantes, étiquettes et registres. Seuls les services sortants (application mobile, ntfy, SMTP, synthèse vocale, volume, scènes, journal de bord) sont simulés, et peuvent être mis en échec. Sont vérifiés : chaque niveau, la nuit, la famille, la percée du silence, l’e-mail et ses pièces jointes, la bascule ntfy et l’attente de ntfy au démarrage, le sujet ntfy critique, l’échec ou le silence de l’e-mail sans retard pour l’appelant, un niveau inconnu, l’anti-doublon et l’escalade de niveau, une mémoire corrompue, les identifiants, la lecture vocale (présence, nuit, silence, enceintes manquantes, volume de l’annonce), et le relais (niveaux, connexion refusée, effacement 1:1 et sur un groupe, absence de boucle, préfixes, démarrage, réparations nouvelles, en rafale, résolues, ignorées ou créées au démarrage), les textes traduits, un e-mail contenant des caractères spéciaux, ntfy sans lien, et le test mensuel (tout fonctionne, canal refusé, entité absente ou indisponible, enceinte éteinte, calendrier et rattrapage).
