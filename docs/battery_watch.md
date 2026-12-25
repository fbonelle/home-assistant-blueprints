# Battery watch — surveillance des piles et batteries

**Français** · [English](battery_watch.en.md) · [Accueil](../README.md)

Version **2026.12.3.2**. Un blueprint autonome qui signale tout de suite chaque pile ou batterie à remplacer, puis envoie un récapitulatif à l’heure choisie. Aucun fichier commun ni composant personnalisé n’est nécessaire. Le formulaire et les messages du blueprint sont en anglais ; ce guide cite ses libellés tels qu’ils apparaissent.

## Installation

1. Utiliser Home Assistant **2026.9 ou plus récent**.
2. [Importer le blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbattery_watch%2Fbattery_watch.yaml).
3. Dans **Paramètres → Appareils et services → Ajouter une intégration**, ajouter **Liste de tâches locale** et créer une liste dédiée, par exemple « Piles et batteries ». La réserver à cette automatisation.
4. Créer une automatisation depuis le blueprint, choisir la liste (**To-do list used by this automation only**), puis renseigner les **Immediate alert actions** et les **Summary actions** (par exemple une notification sur un téléphone ou un script de notification existant).
5. Désactiver l’ancienne automatisation qui envoyait le même récapitulatif, pour ne pas recevoir deux messages.

L’[exemple d’automatisation](../examples/battery_watch/automations.yaml) utilise uniquement des identifiants fictifs. Une liste de tâches locale se crée depuis l’interface ; elle ne peut pas être déclarée en YAML. Adapter le chemin du blueprint si Home Assistant propose un autre nom lors de l’importation.

## Ce qui est signalé

| Situation | Message |
|---|---|
| Niveau de pile strictement inférieur au seuil (20 % par défaut) | `• Living room remote — 18 %` |
| Appareil indisponible depuis plus du délai réglé (6 heures par défaut) | `• Smoke detector — silent for 7 h` |
| Alerte « pile faible » remontée par l’appareil (capteur binaire de classe batterie à « on ») | `• Leak sensor — low battery alert` |

Une pile vide rend souvent l’appareil muet au lieu d’annoncer un niveau bas : c’est pourquoi l’indisponibilité prolongée est signalée. Le délai écarte les coupures passagères d’une passerelle ou d’un service cloud, qui rendent tous ses appareils indisponibles en même temps. L’état « inconnu », transitoire au démarrage, est ignoré. Régler ce délai (**Delay before reporting a silent device**) à 0 désactive cette règle.

Home Assistant oublie à chaque redémarrage depuis quand un appareil est indisponible. Avec une aide **Texte** réservée à cette automatisation (longueur minimale 0, maximale 255), à choisir dans **Text helper that keeps the start of the silences**, le délai continue après un redémarrage. Sans cette aide, il repart de zéro. Elle retient au moins 16 appareils muets à la fois, les plus anciens d’abord.

Seules les entités de classe **batterie** sont examinées : capteurs (`sensor`) et, si l’option est active, capteurs binaires (`binary_sensor`), option **Include the devices' « low battery » alerts**.

Un appareil a souvent deux signaux pour une seule pile : un niveau et une alerte « pile faible ». Il compte alors pour une seule ligne et une seule alerte. La ligne montre le niveau quand il est bas, et reste dans la liste jusqu’à ce que les deux signaux soient revenus à la normale.

## Appareils exclus par défaut

Les téléphones, montres, ordinateurs et onduleurs sont rechargés au quotidien ou suivis ailleurs. Ils sont exclus par défaut :

- intégrations `mobile_app`, `icloud`, `icloud3` et `nut` ;
- appareils du fabricant **Apple**.

L’intégration est lue sur la configuration à laquelle chaque entité est rattachée. Une entité qu’une intégration ne recense plus, mais qui reste rattachée à sa configuration, est donc aussi exclue. Les exclusions se complètent par entité, par appareil ou par étiquette : les entités et appareils portant une étiquette exclue sont ignorés.

## Alerte immédiate et liste des piles

La vérification a lieu toutes les 5 minutes par défaut. Chaque appareil qui **entre** dans la liste des piles à vérifier déclenche les **Immediate alert actions**, une seule fois, et devient un élément de la liste de tâches : `Living room remote — 18 %`. La liste sert de mémoire, y compris après un redémarrage, et n’a pas de limite de taille :

- une pile qui continue de baisser (18 %, 15 %, 9 %…) n’est pas signalée à nouveau ; le libellé de l’élément est simplement actualisé ;
- un appareil signalé n’est considéré comme réparé qu’au-dessus du seuil plus la marge de retour, **Low battery threshold** plus **Recovery margin** (5 points par défaut), ou lorsque son alerte binaire repasse à « off » ; son élément est alors retiré automatiquement. Une pile qui oscille autour du seuil ne produit donc pas de nouvelles alertes ;
- un appareil signalé qui devient muet ou inconnu, par exemple pendant un redémarrage, reste dans la liste et n’est pas signalé une seconde fois ;
- une pile remplacée puis à nouveau faible plus tard est signalée de nouveau.

**Cocher un élément** indique que la pile est prise en compte (commandée, remplacement prévu) : l’appareil quitte le récapitulatif et la notification persistante, sans nouvelle alerte. L’élément reste coché et son libellé à jour jusqu’au remplacement, puis il est retiré. Le décocher le fait revenir dans le récapitulatif.

Les éléments ajoutés à la main dans la liste sont ignorés : seuls ceux créés par l’automatisation, reconnaissables à leur description `battery_watch:<entité>`, sont gérés. Ne pas modifier cette description.

**Première vérification.** Avec une liste vide, la première vérification signale en une seule alerte tous les appareils déjà concernés.

## Récapitulatif et notification persistante

À l’heure et aux jours choisis, les **Summary actions** reçoivent la liste complète des piles à vérifier. Le récapitulatif n’est envoyé que s’il y a quelque chose à signaler, sauf si l’option **Also send the summary when everything is fine** est active. **Menu → Exécuter les actions** envoie le récapitulatif immédiatement, ce qui permet de tester les actions.

Une notification persistante Home Assistant, propre à cette automatisation, est réécrite quand un appareil entre dans la liste ou en sort, quand un élément est coché ou décoché, et à l’heure du récapitulatif. Elle est retirée lorsque plus rien n’est à vérifier. Un niveau qui baisse ou une heure d’indisponibilité de plus ne la réécrit pas : la liste de tâches, elle, montre toujours les valeurs actuelles. Elle peut être désactivée (**Keep a persistent notification up to date**).

Son identifiant commence par `battery_watch_list_`. Avec le relais du [système de notifications](notification_system.md), ajouter ce préfixe à **Prefixes never forwarded** évite de recevoir chaque pile deux fois sur le téléphone, par l’alerte et par cette notification. Les erreurs de configuration ont un autre identifiant et restent envoyées.

Les conditions supplémentaires, **Extra conditions for sending the alerts and the summary** (par exemple : personne à la maison) s’appliquent aux alertes et au récapitulatif. La mémoire et la notification persistante restent à jour même lorsque ces conditions échouent ; un appareil détecté pendant ce temps est ajouté à la liste et n’est pas signalé une seconde fois.

## Variables disponibles dans les actions

| Variable | Contenu |
|---|---|
| `battery_title` | Titre prêt à l’emploi : `🔋 Battery to replace (2)` ou `Batteries to check (3)`. |
| `battery_message` | Une ligne par appareil, triée par nom : les nouveaux appareils pour l’alerte, tous les appareils pour le récapitulatif. |
| `battery_new` | Liste des nouveaux appareils. |
| `battery_all` | Liste des appareils à vérifier, hors éléments cochés. |
| `battery_acknowledged` | Liste des appareils dont l’élément est coché. |
| `battery_count` | Nombre d’appareils à vérifier, hors éléments cochés. |

Chaque élément de liste contient `e` (entité), `n` (nom), `r` (raison : `level`, `silent` ou `alert`), `v` (niveau en %, pour `level`) et `h` (heures d’indisponibilité, pour `silent`).

Exemple avec un script de notification existant :

```yaml
alert_actions:
  - action: script.notification_maison
    data:
      title: "{{ battery_title }}"
      message: "{{ battery_message }}"
```

## Configuration incorrecte

Une liste de tâches absente, indisponible ou qui ne permet pas d’ajouter, modifier, supprimer et décrire ses éléments, une aide Texte absente, trop courte ou déjà utilisée ailleurs, ou un réglage hors limites, bloque l’automatisation sans modifier la liste. Le problème est affiché dans une notification persistante et écrit dans le journal `battery_watch`.

## Limites

- Le blueprint lit les niveaux annoncés par les intégrations ; il ne mesure pas l’état réel des piles.
- Un appareil indisponible pour une autre raison qu’une pile vide (prise débranchée, passerelle en panne au-delà du délai) est aussi signalé comme muet.
- Les exclusions par fabricant comparent le nom déclaré par l’intégration, sans tenir compte des majuscules.

[Historique](../CHANGELOG.md) · [Origine et licence](../NOTICE.md)
