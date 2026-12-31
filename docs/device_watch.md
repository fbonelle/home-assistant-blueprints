# Device watch — surveillance des appareils injoignables

**Français** · [English](device_watch.en.md) · [Accueil](../README.md)

Version **2026.12.4.0**. Un blueprint autonome qui signale une fois chaque appareil qui ne répond plus, puis son retour. Il laisse de côté ce qui s’éteint ou quitte la maison tous les jours, et une intégration entière qui tombe fait une seule ligne. Aucun fichier commun ni composant personnalisé n’est nécessaire. Le formulaire et les messages du blueprint sont en anglais ; ce guide cite ses libellés tels qu’ils apparaissent.

## Installation

1. Utiliser Home Assistant **2026.9 ou plus récent**.
2. [Importer le blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fdevice_watch%2Fdevice_watch.yaml).
3. Dans **Paramètres → Appareils et services → Ajouter une intégration**, ajouter **Liste de tâches locale** et créer une liste dédiée, par exemple « Appareils injoignables ». La réserver à cette automatisation.
4. Créer une automatisation depuis le blueprint, choisir la liste (**To-do list used by this automation only**), puis renseigner **Actions when devices no longer respond** et **Actions when devices respond again** (par exemple une notification sur un téléphone ou un script de notification existant).

L’[exemple d’automatisation](../examples/device_watch/automations.yaml) utilise uniquement des identifiants fictifs. Une liste de tâches locale se crée depuis l’interface ; elle ne peut pas être déclarée en YAML. Adapter le chemin du blueprint si Home Assistant propose un autre nom lors de l’importation.

## Ce qui est signalé

Un appareil ne répond plus quand **toutes** ses entités sont `unavailable` depuis le délai réglé (**Delay before reporting a device**, 30 minutes par défaut). Une seule entité qui répond encore suffit à l’écarter. L’état `unknown` est un état normal, par exemple pour un bouton jamais utilisé.

| Situation | Message |
|---|---|
| Un appareil | `• Leak sensor — TS0207, Zigbee — since 08:00` |
| Un appareil et ceux qui passent par lui | `• Water timer — WT-02, MQTT — since 08:00 (and 2 behind it)` |
| Une intégration dont plus rien ne répond | `• Netatmo — whole integration, 3 devices — since 08:00` |
| Un retour | `• Leak sensor — unreachable for 1 h 12 min` |

La ligne donne le modèle et l’intégration : deux appareils du même nom se distinguent. Tous les appareils détectés au même contrôle partent en un seul message.

**Intégration entière.** À partir de deux appareils muets, si plus aucun appareil de la même configuration ne répond, c’est elle qui est signalée. Les services de cette intégration (une mise à jour, par exemple) ne comptent pas. Quand elle revient, l’appareil qui manque encore est signalé à son tour.

**Second regard.** Quand quelque chose a changé, l’automatisation regarde de nouveau deux minutes plus tard et ne signale que ce qui est toujours vrai. Après un redémarrage ou le retour d’une intégration, les appareils reviennent en effet l’un après l’autre.

## Ce qui est laissé de côté

- **Excluded integrations** : les intégrations dont les appareils s’éteignent ou quittent la maison tous les jours. Par défaut : `androidtv_remote`, `apple_tv`, `browser_mod`, `cast`, `dlna_dmr`, `icloud`, `icloud3` et `mobile_app`. Toute autre intégration s’ajoute par son domaine.
- **Les clients d’un routeur** : un appareil relié à un autre et qui porte un suivi de présence est toujours ignoré.
- **Les services** : Home Assistant distingue un équipement d’un service (météo, calendrier, application, dépôt personnalisé, moniteur). **Also report services** les ajoute.
- **Excluded devices** et **Excluded labels** : des appareils choisis, ou ceux qui portent une étiquette.

Un appareil déjà signalé puis exclu, désactivé ou supprimé quitte la liste sans message.

## Avec une autre surveillance

[Integration watchdog](integration_watchdog.md) relance une intégration en panne et prévient quand ses tentatives ne suffisent pas. Pour ne pas être prévenu deux fois, indiquer ces intégrations, par leur domaine, dans **Integrations watched by another automation**. Quand plus rien n’y répond, Device watch n’envoie rien : la panne est seulement notée dans la liste, déjà cochée. Un appareil qui tombe seul, pendant que les autres répondent, reste signalé ici.

## La liste de tâches

La liste sert de mémoire, y compris après un redémarrage, et n’a pas de limite de taille :

- une panne est signalée une seule fois, tant que l’appareil n’est pas revenu ;
- son élément est retiré au retour de l’appareil ;
- **cocher un élément** signifie que son retour ne sera pas annoncé, et le retire de l’envoi manuel ;
- les éléments ajoutés à la main sont ignorés. Seuls ceux dont la description commence par `device_watch:` sont gérés ; ne pas modifier cette description.

Un message qui échoue est renvoyé au contrôle suivant. **Menu → Exécuter les actions** renvoie la liste complète des pannes en cours, ce qui permet d’essayer les actions ; rien ne part quand tout répond.

## Variables disponibles dans les actions

| Variable | Contenu |
|---|---|
| `device_title` | Titre prêt à l’emploi : `🔴 Unreachable devices (2)` ou `🟢 Devices back (1)`. |
| `device_message` | Une ligne par appareil, triées par nom. |
| `device_new` | Pannes qui viennent d’être détectées. |
| `device_all` | Toutes les pannes en cours, sauf celles qui sont cochées. |
| `device_count` | Nombre de pannes en cours, sauf celles qui sont cochées. |
| `device_back` | Appareils revenus : `name` et `minutes` (durée de la panne). |

Chaque élément de `device_new` et `device_all` contient `id` (identifiant de l’appareil, vide pour une intégration entière), `entry` (configuration de l’intégration), `name`, `details` (modèle et intégration), `since` (horodatage du début), `more` (nombre d’appareils qui passent par lui) et `whole` (vrai pour une intégration entière). Ils permettent d’écrire le message dans une autre langue :

```yaml
alert_actions:
  - action: script.home_notification
    data:
      title: "Appareils injoignables"
      message: >-
        {% for d in device_new %}{{ d.name }} ({{ d.details }}), depuis {{ d.since | timestamp_custom('%H:%M') }}
        {% endfor %}
```

## Configuration invalide

Une liste de tâches absente, indisponible ou incapable d’ajouter, de modifier, de supprimer et de décrire ses éléments, ou un réglage hors limites, arrête l’automatisation sans modifier la liste. Le problème apparaît dans une notification persistante et dans le journal `device_watch`.

## Limites

- Home Assistant oublie à chaque redémarrage depuis quand un appareil est indisponible : le délai repart alors de zéro pour une panne qui n’a pas encore été signalée.
- Un appareil dont l’intégration garde le dernier état connu, sans passer à `unavailable`, n’est pas vu.
- Le blueprint ne sait pas pourquoi un appareil se tait : une prise coupée et une panne se ressemblent.

[Historique](../CHANGELOG.md) · [Origine et licence](../NOTICE.md)
