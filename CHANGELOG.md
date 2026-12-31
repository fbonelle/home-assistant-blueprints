# Historique

**Français** · [English](CHANGELOG.en.md)

## Device watch 2026.12.4.0 — 2026-12-31

- Nouveau blueprint **Device watch** : chaque appareil qui ne répond plus est signalé une fois, avec son modèle et son intégration, puis à son retour.
- Les appareils éteints tous les jours sont exclus par intégration (téléviseurs, enceintes, téléphones), ainsi que les services et les clients des routeurs.
- Une intégration entière qui tombe fait une seule ligne, ou aucune si une autre automatisation la surveille déjà.

## Lighting 2026.12.4.1 — 2026-12-28

- Suppression du réglage interne `max_exceeded`, sans effet avec le mode `restart` et signalé par l’intégration Spook dans les réparations de Home Assistant. Le comportement ne change pas.

## Home Assistant 2026.12.4 — 28 décembre 2026

- Tous les tests réussissent avec Home Assistant 2026.12.4 : nouvelles versions des blueprints.
- Battery watch : 2026.12.4.0 (précédemment 2026.12.3.2).
- Integration watchdog : 2026.12.4.0 (précédemment 2026.12.3.0).
- Lighting remotes and automatic switch-off : 2026.12.4.0 (précédemment 2026.12.3.1).
- Notification system : 2026.12.4.0 (précédemment 2026.12.3.4).
- UPS watch : 2026.12.4.0 (précédemment 2026.12.3.2).

## Notification system 2026.12.3.4 — 2026-12-25

- Nouveau blueprint **Monthly test** : une fois par mois, un message de test part sur chaque téléphone, sujet ntfy et adresse e-mail choisi, les enceintes sont contrôlées, et le résultat nomme ce qui ne fonctionne plus.
- Répartiteur et relais : les textes affichés sur les téléphones (sous-titres iPhone, titre d’un message de secours, titre d’une notification qui n’en a pas) se traduisent dans les réglages.
- E-mail : un titre ou un texte contenant `<`, `>` ou `&` s’affiche tel quel au lieu de casser la mise en page.
- ntfy : un message envoyé sans lien ni icône n’est plus refusé.

## Notification system 2026.12.3.3 — 2026-12-25

- Relais : les nouvelles réparations de Home Assistant (intégration à reconnecter, fonction retirée, redémarrage requis…) peuvent être envoyées sur le téléphone, en un seul message qui liste ce qui reste à faire et s’efface une fois tout traité. Nouveau réglage **Title of the repairs message**, vide par défaut.
- Relais : une connexion refusée et une adresse bannie arrivent en `warning` et non plus en `info`. Une liste de marqueurs personnalisée doit être complétée avec « Login attempt failed » et « Banning IP address ».
- Relais : l’effacement peut viser un groupe de téléphones.
- Répartiteur : `rewritten` et `notif_id` sont documentés pour les automatisations qui répètent le même contrôle.

## Notification system 2026.12.3.2 — 2026-12-25

- Alerte critique : elle est lue à voix haute même quand la lecture vocale est coupée. Le nouveau réglage **Levels read even when muted** choisit ces niveaux.
- Alerte critique : elle peut aussi partir vers un sujet ntfy réservé (**ntfy entity of critical messages**), en priorité maximale, en ajoutant `critical` à **Levels sent to ntfy**. Un push refusé par le service de l’application mobile ne remonte pas au script : deux canaux valent mieux qu’une bascule.
- Un serveur SMTP qui ne répond pas ne retarde plus l’automatisation appelante : le répartiteur n’attend qu’un canal, les copies partent en arrière-plan.
- Un niveau inconnu, par exemple `error`, est traité en `warning` et signalé dans le journal, au lieu d’arriver en `info` sans trace.
- Un échec de ntfy ne renvoie plus un message que l’application mobile a déjà reçu.

## Lighting 2026.12.3.1 — Battery watch 2026.12.3.2 — UPS watch 2026.12.3.2 — 2026-12-25

- Éclairage : une lampe ou un groupe ZHA éteint au niveau 1 se rallume au niveau 2. En Zigbee, le niveau 1 éteint de nombreuses lampes.
- Éclairage : *Cooler white* et *Warmer white*, à l’appui comme au maintien, avancent pas à pas sur une lampe couleur sans blanc réglable. Le blanc affiché est déduit de sa couleur ; jusqu’ici, la même commande était répétée.
- Battery watch : un appareil qui a un niveau de pile et une alerte « pile faible » compte pour une seule ligne et une seule alerte. Les éléments en double déjà dans la liste sont réunis.
- Battery watch : avec une aide Texte facultative (**Text helper that keeps the start of the silences**), un redémarrage de Home Assistant ne remet plus à zéro le délai des appareils muets.
- Battery watch et UPS watch : l’option de journal écrit réellement dans le journal, sans configuration de l’intégration logger.

## UPS watch 2026.12.3.1 — 2026-12-25

- **Nouveau réglage obligatoire** : une aide Texte par onduleur (**Text helper that keeps the state of the UPS**), longueur maximale 255. Elle retient l’état du secteur et ce qui a déjà été signalé.
- Le retour du secteur et le retour du contact ne sont plus perdus quand ils arrivent pendant l’envoi de l’alerte, pendant un redémarrage de Home Assistant ou après plus de 24 heures. Leur durée est la durée réelle.
- Une coupure en cours au démarrage de Home Assistant est signalée. Le code d’état remplace un événement de l’application Network UPS Tools qui n’a pas été reçu.
- Une perte de contact pendant une coupure ne répète plus les messages, et une batterie à remplacer n’est plus signalée à nouveau après un redémarrage.
- Une alarme qui en remplace une autre est signalée.
- Une action de notification qui échoue ne retient plus le message suivant, et l’alerte de configuration disparaît une fois les réglages corrigés.

## Notification system 2026.12.3.1 — Battery watch 2026.12.3.1 — 2026-12-25

- Notifications : la nuit, les messages arrivent réellement sans son sur iPhone. Le mot `none` était envoyé sous une forme que l’application iOS ne reconnaît pas. Le nouveau réglage **Levels that ring at night** choisit les niveaux qui sonnent quand même (`critical` par défaut) ; `critical` sonne toujours. La bascule de secours ntfy suit la même règle.
- Notifications : une notification persistante réécrite avec le même texte alors qu’elle est encore affichée n’est plus renvoyée au téléphone à chaque contrôle, mais une fois par jour au plus.
- Notifications : un message dont l’empreinte ne contient que des chiffres n’échappe plus à l’anti-doublon, la mémoire s’adapte à la longueur de l’aide, et fermer une notification ignorée par le relais n’envoie plus d’ordre d’effacement au téléphone.
- Battery watch : la notification persistante de la liste n’est plus réécrite à chaque heure d’indisponibilité ni à chaque baisse de niveau. Son identifiant commence désormais par `battery_watch_list_`, distinct de celui des erreurs de configuration, qui disparaissent dès que les réglages sont corrigés.

## Home Assistant 2026.12.3 — 20 décembre 2026

- Tous les tests réussissent avec Home Assistant 2026.12.3 : nouvelles versions des blueprints.
- Battery watch : 2026.12.3.0 (précédemment 2026.12.2.0).
- Integration watchdog : 2026.12.3.0 (précédemment 2026.12.2.0).
- Lighting remotes and automatic switch-off : 2026.12.3.0 (précédemment 2026.12.2.1).
- Notification system : 2026.12.3.0 (précédemment 2026.12.2.0).
- UPS watch : 2026.12.3.0 (précédemment 2026.12.2.0).

## Lighting 2026.12.2.1 — 2026-12-15

- Un groupe de lampes ZHA allumé par une télécommande après une extinction depuis le tableau de bord ou un assistant vocal ne s’allume plus à pleine luminosité : le niveau mémorisé par ZHA à l’extinction est envoyé avec la transition. Sans niveau mémorisé, la lampe est allumée sans transition et reprend son propre niveau.

## Home Assistant 2026.12.2 — 10 décembre 2026

- Tous les tests réussissent avec Home Assistant 2026.12.2 : nouvelles versions des blueprints.
- Battery watch : 2026.12.2.0 (précédemment 2026.12.1.0).
- Integration watchdog : 2026.12.2.0 (précédemment 2026.12.1.0).
- Lighting remotes and automatic switch-off : 2026.12.2.0 (précédemment 2026.12.1.0).
- Notification system : 2026.12.2.0 (précédemment 2026.12.1.0).
- UPS watch : 2026.12.2.0 (précédemment 2026.12.1.0).

## Home Assistant 2026.12.1 — 8 décembre 2026

- Tous les tests réussissent avec Home Assistant 2026.12.1 : nouvelles versions des blueprints.
- Battery watch : 2026.12.1.0 (précédemment 2026.12.0.0).
- Integration watchdog : 2026.12.1.0 (précédemment 2026.12.0.0).
- Lighting remotes and automatic switch-off : 2026.12.1.0 (précédemment 2026.12.0.1).
- Notification system : 2026.12.1.0 (précédemment 2026.12.0.0).
- UPS watch : 2026.12.1.0 (précédemment 2026.12.0.0).

## UPS watch 2026.12.0.0 — 2026-12-06

- Nouveau blueprint : surveillance d’un onduleur NUT (passage sur batterie, usage bref, retour du secteur, batterie faible ou à remplacer, alarmes, perte de contact avec relance facultative de l’application), avec un niveau de notification par événement.

## Lighting 2026.12.0.1 — 2026-12-03

- Prise en charge de la télécommande IKEA BILRESA à deux boutons via Matter.

## Home Assistant 2026.12.0 — 3 décembre 2026

- Tous les tests réussissent avec Home Assistant 2026.12.0 : nouvelles versions des blueprints.
- Battery watch : 2026.12.0.0 (précédemment 2026.11.3.1).
- Integration watchdog : 2026.12.0.0 (précédemment 2026.11.3.1).
- Lighting remotes and automatic switch-off : 2026.12.0.0 (précédemment 2026.11.3.1).
- Notification system : 2026.12.0.0 (précédemment 2026.11.3.1).

## 2026.11.3.1 — 2026-11-25

- Compatibilité glissante : version minimale égale au mois de Home Assistant validé moins trois mois calendaires ; prérequis et tests synchronisés automatiquement.
- Vérification de cette version minimale avant toute publication automatique.
- Toutes les familles passent à **2026.11.3.1**.
- Le répartiteur enregistre les envois acceptés par un canal et fonctionne aussi lorsque le journal de bord est désactivé.
- Battery Watch retente une alerte immédiate en échec au scan suivant.
- Les annonces critiques utilisent le volume du clip sur les enceintes Sonos compatibles et le volume courant sur les autres enceintes.

## Home Assistant 2026.11.3 — 25 novembre 2026

- Tous les tests réussissent avec Home Assistant 2026.11.3 : nouvelles versions des blueprints.
- Battery watch : 2026.11.3.0 (précédemment 2026.11.2.0).
- Integration watchdog : 2026.11.3.0 (précédemment 2026.11.2.0).
- Lighting remotes and automatic switch-off : 2026.11.3.0 (précédemment 2026.11.2.0).
- Notification system : 2026.11.3.0 (précédemment 2026.11.2.0).

## Home Assistant 2026.11.2 — 23 novembre 2026

Première version publiée, validée avec Home Assistant 2026.11.2.

- Battery watch : 2026.11.2.0.
- Integration watchdog : 2026.11.2.0.
- Lighting remotes and automatic switch-off : 2026.11.2.0.
- Notification system : 2026.11.2.0.
