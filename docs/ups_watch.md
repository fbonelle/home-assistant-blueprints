# UPS watch

**Français** · [English](ups_watch.en.md) · [Accueil](../README.md)

Version **2026.12.3.1**. Un blueprint autonome qui surveille un onduleur suivi par l’intégration NUT : passage sur batterie, usage bref de la batterie, retour du secteur, batterie faible, batterie à remplacer et perte de contact. Chaque événement a son niveau de notification, réglable. Le formulaire et les messages sont en anglais ; ce guide cite ses libellés tels qu’ils apparaissent.

## Installation

1. Utilisez Home Assistant **2026.9 ou plus récent**, avec l’intégration **Network UPS Tools (NUT)** configurée pour l’onduleur.
2. [Importez le blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fups_watch%2Fups_watch.yaml).
3. Créez une aide **Texte** par onduleur (Paramètres → Appareils et services → Entrées), longueur minimale **0** et maximale **255**.
4. Créez une automatisation par onduleur à partir du blueprint, choisissez son capteur **Status code** et son aide, puis renseignez les **Notification actions**.

Aucun fichier de configuration ni redémarrage n’est nécessaire. Les [exemples](../examples/ups_watch/automations.yaml) décrivent un onduleur branché sur Home Assistant et un onduleur suivi par un NAS ; leurs identifiants sont fictifs.

## Deux sources de détection

L’intégration NUT lit l’onduleur **une fois par minute**. Une coupure plus courte peut donc passer inaperçue dans le capteur **Status code**.

- **Onduleur branché sur Home Assistant**, servi par l’application **Network UPS Tools** : indiquez le nom de l’onduleur dans l’application (**UPS name in the local Network UPS Tools app**, le champ *name* de sa section *devices*). L’application envoie l’événement `nut.ups_event` dès que l’onduleur change d’état ; le blueprint l’utilise pour le passage sur batterie, le retour du secteur et la batterie faible. Le capteur **Status code** remplace un événement qui n’a pas été reçu : passage sur batterie signalé en deux minutes au plus, retour du secteur en trois minutes au plus.
- **Onduleur suivi par un autre serveur NUT** (un NAS, par exemple) : laissez ce champ vide. Le capteur **Status code** est alors la seule source. Avec **Report a battery use seen only through charging**, un onduleur qui se met à charger sans avoir été vu sur batterie est signalé comme un usage bref de la batterie.

Pour l’application **Network UPS Tools**, une interrogation de l’onduleur toutes les deux secondes (`pollinterval = "2"` dans la configuration de l’appareil) détecte les coupures courtes plus sûrement que la valeur de 15 secondes souvent utilisée.

## Ce que retient l’aide Texte

L’aide garde l’état de l’onduleur (secteur ou batterie, depuis quand) et ce qui a déjà été signalé. À chaque changement, et une fois par minute, l’automatisation compare l’onduleur à cette mémoire et n’envoie un message que pour ce qui a changé. Un contrôle sans rien à faire ne laisse ni trace ni entrée dans le journal.

- Un redémarrage de Home Assistant ou un rechargement de l’automatisation pendant une coupure ne perd rien et ne répète rien : le retour du secteur est annoncé avec la durée réelle de la coupure.
- Une coupure en cours au démarrage de Home Assistant est signalée.
- Une perte de contact pendant une coupure ne répète pas les messages.
- L’état du secteur est enregistré sur disque dès qu’il change : il est conservé même si Home Assistant est lui-même privé de courant.

Utilisez une aide par automatisation. Pour repartir de zéro, videz-la.

## Événements signalés

| Événement | Détection | Niveau par défaut |
|---|---|---|
| Passage sur batterie (`on_battery`) | Événement `ONBATT`, ou `OB` dans le code d’état, sans retour du secteur avant le délai **Duration below which a battery use counts as short** | `critical` |
| Usage bref de la batterie (`short_use`) | Retour du secteur avant ce délai, ou charge sans passage sur batterie observé | `warning` |
| Retour du secteur (`back_on_mains`) | Événement `ONLINE`, ou fin de `OB`, après un passage sur batterie signalé ; le message donne la durée | `info` |
| Batterie faible (`low_battery`) | Événement `LOWBATT`, ou `LB` dans le code d’état ; une fois par coupure | `critical` |
| Batterie à remplacer (`replace_battery`) | `RB` dans le code d’état, signalé une fois par apparition | `warning` |
| Alarme (`alarm`) | Nouvelle valeur du capteur **Alarms sensor**, avec son texte, même si elle en remplace une autre ; contrôlée chaque minute | celui de la batterie à remplacer |
| Onduleur injoignable (`unreachable`) | Capteur **Status code** indisponible pendant le délai **Delay before the UPS counts as unreachable** | `warning` |
| Onduleur de nouveau joignable (`reachable_again`) | Retour du capteur, uniquement après une alerte d’onduleur injoignable | `info` |

Les messages indiquent la charge et l’autonomie lorsque les capteurs facultatifs **Battery charge sensor** et **Battery runtime sensor** sont renseignés.

## Réglages

| Réglage | Valeur par défaut | Rôle |
|---|---|---|
| Status code sensor | — | Capteur « Code d’état » de l’onduleur. |
| Text helper that keeps the state of the UPS | — | Aide Texte réservée à cette automatisation, longueur maximale 255. |
| Name in notifications | nom de l’appareil | Nom affiché dans les messages. |
| UPS name in the local Network UPS Tools app (optional) | vide | Active les événements de l’application (voir plus haut). |
| Battery charge sensor (optional) · Battery runtime sensor (optional) | vides | Cités dans les messages. |
| Alarms sensor (optional) | vide | Signale chaque nouvelle alarme de l’onduleur. |
| Duration below which a battery use counts as short (seconds) | 10 | Un retour du secteur plus rapide donne un seul message d’usage bref ; 0 signale chaque passage sur batterie immédiatement. |
| Report a battery use seen only through charging | activé | Uniquement sans les événements de l’application. |
| Delay before the UPS counts as unreachable (seconds) | 300 | Durée d’indisponibilité avant la relance ou l’alerte, contrôlée chaque minute. |
| App to restart when the UPS is unreachable (optional) | vide | Application relancée une fois par perte de contact ; l’alerte ne part que si l’onduleur reste injoignable le même délai après la relance. Nécessite Home Assistant OS ou Supervised. |
| Notification levels | voir le tableau des événements | `critical`, `warning`, `info`, `technical`, ou `none` pour ne rien envoyer. |
| Notification actions | notification persistante | Actions lancées pour chaque événement dont le niveau n’est pas `none`. |
| Extra conditions for the notifications | aucune | Bloquent les notifications, pas la relance de l’application. |
| Log the events | désactivé | Journal `ups_watch`, niveau INFO. |

## Variables disponibles dans les actions

| Variable | Contenu |
|---|---|
| `ups_title` | Titre prêt à l’emploi, par exemple `🔋 Living room UPS: on battery`. |
| `ups_message` | Message détaillé : charge, autonomie, durée. |
| `ups_level` | Niveau réglé pour l’événement : `critical`, `warning`, `info` ou `technical`. |
| `ups_event` | Identifiant de l’événement, cité entre parenthèses dans le tableau des événements. |
| `ups_name` | Nom de l’onduleur. |

Les niveaux par défaut correspondent à ceux du répartiteur du [Notification system](notification_system.md) :

```yaml
notification_actions:
  - action: script.notify_dispatch_global
    data:
      title: "{{ ups_title }}"
      message: "{{ ups_message }}"
      level: "{{ ups_level }}"
```

## Configuration incorrecte

Un capteur **Status code** absent, une aide Texte absente, trop courte ou déjà utilisée ailleurs, un capteur facultatif supprimé, un délai hors limites ou une application à relancer sans Home Assistant OS ni Supervised bloquent l’automatisation. Le problème est affiché dans une notification persistante, retirée une fois les réglages corrigés, et écrit dans le journal `ups_watch`.

## Limites

- Le blueprint lit ce que l’onduleur annonce. Un onduleur qui ne passe pas sur batterie (batterie usée, appareil branché sur une prise seulement protégée contre les surtensions) n’envoie aucun événement : seul un test sur place le révèle.
- Sans les événements de l’application, une coupure plus courte qu’une lecture de l’intégration n’est vue qu’à travers la recharge qui suit, et seulement si l’onduleur annonce sa charge (`CHRG`).
- Un message n’est envoyé qu’une fois : si le téléphone ou le réseau est injoignable à ce moment-là (box non secourue, par exemple), il n’est pas renvoyé. Le message de retour du secteur donne alors la durée de la coupure.
- Un onduleur injoignable au démarrage de Home Assistant est signalé après le délai réglé, sauf s’il l’avait déjà été ; s’il redevient joignable entre-temps, rien n’est envoyé.

[Historique](../CHANGELOG.md) · [Origine et licence](../NOTICE.md)
