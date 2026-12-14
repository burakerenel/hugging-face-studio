# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · Français · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**Dites ce que vous voulez, votre ordinateur le fait.**

Un modèle intelligent (Claude, GPT ou Gemini) planifie le travail et rédige les prompts. De petits modèles ouverts de Hugging Face, choisis selon votre matériel, l'exécutent sur votre propre machine. Après l'installation, tout se passe dans l'application.

![Explore](images/explore.png)

## Ce que vous pouvez faire

- **Créer :** images, vidéos, musique, voix off, modèles 3D
- **Comprendre :** photos, enregistrements, documents, tableaux
- **Combiner :** dessiner, détourer, passer en 3D, en une seule phrase
- **Explorer :** plus de 50 flux prêts à l'emploi, lancés en un clic

## Exemple

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

Chanson générée par IA à partir de ces deux phrases :

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## Installation

Il vous faut Python 3.11 à 3.14, Git et une connexion internet.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

Le programme d'installation crée `.venv` et choisit la version CUDA de PyTorch s'il détecte une carte NVIDIA. Apple Silicon utilise Metal. Les autres machines utilisent le processeur, ce qui est lent.

## Premiers pas

1. Ouvrez **Settings** et connectez un compte : connexion par navigateur (Claude Console, ChatGPT, OpenRouter) ou clé API (Gemini, Grok, Z.ai aussi). Le fournisseur peut facturer l'utilisation. + Ollama, LM Studio.
2. Décrivez votre demande dans **Create** ou choisissez un exemple dans **Explore**.
3. Appuyez sur **Start**. Les modèles nécessaires se téléchargent seuls la première fois.
4. Suivez l'avancement dans **Processes** et enregistrez le résultat.

![Processes](images/process.png)

## Les pages

- **Create :** écrire ou parler, joindre des fichiers, choisir le modèle intelligent
- **Explore :** flux prêts à l'emploi et les vôtres, décrits avec vos mots
- **Processes :** le prompt, le modèle et le résultat de chaque étape
- **Personas :** voix et personnages. Ne clonez que les voix pour lesquelles vous avez une autorisation
- **Knowledge :** informations et règles toujours appliquées
- **Models :** le modèle standard de chaque tâche
- **Tokens :** consommation et coût estimé
- **Storage** et **System :** libérer de l'espace et suivre la charge en direct

## Et aussi

### Tous les modèles de Hugging Face

La page **Hugging Face** permet de chercher parmi tous les modèles publics et de voir lesquels fonctionnent sur votre ordinateur, avec la mémoire estimée. **I'm feeling lucky** tire au hasard un modèle adapté et crée quelque chose avec lui.

![Tous les modèles de Hugging Face](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### Plusieurs ordinateurs

Sur la page **Computers**, cet ordinateur réfléchit et les autres machines de votre réseau font le travail. Installez aussi l'application sur l'autre ordinateur, activez **Let this computer help others** et saisissez ici le code affiché. La carte montre en direct qui fait quoi. Vous pouvez nommer les ordinateurs, répartir les types de travail, interrompre une étape et la relancer ailleurs.

![Plusieurs ordinateurs](images/cluster.png)

### Depuis Claude

**Settings > Connect to Claude** ajoute l'application comme serveur MCP à Claude Desktop ou Claude Code. Claude planifie, vos modèles locaux travaillent. La connexion reste désactivée tant que vous ne l'activez pas.

## Comment les modèles sont choisis

Chaque tâche a un seul modèle standard : une même demande utilise donc toujours les mêmes modèles. Vous pouvez le changer dans **Models**. Si vous nommez un autre modèle dans votre demande, il pourra aussi être utilisé.

L'application mesure la mémoire nécessaire et ne propose que les modèles adaptés à votre machine. Les fichiers pickle et le code personnalisé des dépôts de modèles ne sont jamais chargés.

## Stockage

Les modèles se trouvent dans `models/` et les résultats dans `outputs/`, dans le dossier de l'application. La variable d'environnement `HUGGING_FACE_STUDIO_HOME` déplace les deux. La page **Storage** supprime les modèles inutilisés depuis longtemps. Le nettoyage automatique reste désactivé tant que vous ne l'activez pas.

## Confidentialité

Le modèle intelligent connecté reçoit votre demande, un résumé de votre matériel, la liste des modèles, la base de connaissances choisie, le texte des documents joints, les colonnes et premières lignes des tableaux, ainsi que les étiquettes et transcriptions obtenues. De petits aperçus des photos et vidéos sont aussi envoyés, sauf si vous désactivez cette option dans les réglages. Les fichiers multimédias complets et les modèles locaux restent sur votre ordinateur. Les clés sont conservées dans le Trousseau de macOS ou le Gestionnaire d'identification de Windows.

Les ordinateurs connectés ne reçoivent que les fichiers et les prompts des étapes qu'ils exécutent, chiffrés et par le réseau local. Tant que la connexion à Claude est activée, Claude peut lire les résultats et utiliser les fichiers que vous indiquez.

## État du projet

Version précoce, testée sur un Apple M3 avec 16 Go. L'installation et le démarrage fonctionnent aussi sous Windows 11 avec une NVIDIA GTX 1650 Ti (4 Go), où l'installateur a choisi la version CUDA de PyTorch. La génération sous Windows et avec des cartes NVIDIA n'a pas encore été testée. L'interface existe en anglais et en turc. Le travail à plusieurs ordinateurs n'a été testé pour l'instant qu'entre des processus séparés sur un seul Mac.

## Licence

Apache-2.0. Chaque modèle a sa propre licence ; vérifiez-la avant d'utiliser les résultats. Ce projet communautaire indépendant n'est pas affilié à Hugging Face.

*Traduction réalisée avec l'IA. Les corrections sont les bienvenues. La [version anglaise](../README.md) fait référence.*
