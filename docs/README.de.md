# Hugging Face Studio

[English](../README.md) · Deutsch · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**Sag, was du willst. Dein Computer macht es.**

Ein kluges Modell (Claude, GPT oder Gemini) plant die Arbeit und schreibt die Prompts. Kleine offene Modelle von Hugging Face, passend zu deiner Hardware ausgewählt, führen sie auf deinem eigenen Rechner aus. Nach der Installation passiert alles in der App.

![Explore](images/explore.png)

## Was du damit machen kannst

- **Erzeugen:** Bilder, Videos, Musik, Sprachaufnahmen, 3D-Modelle
- **Verstehen:** Fotos, Aufnahmen, Dokumente, Tabellen
- **Kombinieren:** zeichnen, freistellen, in 3D umwandeln, alles in einem Satz
- **Entdecken:** über 50 fertige Abläufe, die mit einem Klick starten

## Beispiel

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

Dieser Song wurde mit KI aus diesen zwei Sätzen erzeugt:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## Installation

Du brauchst Python 3.11 bis 3.14, Git und eine Internetverbindung.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

Das Installationsprogramm legt `.venv` an und wählt bei einer NVIDIA-Grafikkarte die CUDA-Version von PyTorch. Apple Silicon nutzt Metal. Andere Rechner verwenden den Prozessor, das ist langsam.

## Erste Schritte

1. Öffne **Settings** und verbinde ein Konto: Anmeldung im Browser (Claude Console, ChatGPT, OpenRouter) oder API-Schlüssel (auch Gemini, Grok, Z.ai). Die Nutzung kann beim Anbieter Kosten verursachen. + Ollama, LM Studio.
2. Schreibe unter **Create**, was du möchtest, oder wähle unter **Explore** ein Beispiel.
3. Drücke **Start**. Benötigte Modelle werden beim ersten Mal automatisch heruntergeladen.
4. Sieh unter **Processes** live zu und speichere das Ergebnis.

![Processes](images/process.png)

## Die Seiten

- **Create:** Text oder Sprache eingeben, Dateien anhängen, kluges Modell wählen
- **Explore:** fertige Abläufe und eigene, die du in normalen Worten beschreibst
- **Processes:** jeder Schritt mit Prompt, Modell und Ergebnis
- **Personas:** Stimmen und Figuren. Klone nur Stimmen, für die du die Erlaubnis hast
- **Knowledge:** Informationen und Regeln, die immer gelten sollen
- **Models:** das Standardmodell für jede Aufgabe
- **Tokens:** Verbrauch und geschätzte Kosten
- **Storage** und **System:** Speicherplatz aufräumen, Auslastung live ansehen

## Noch mehr

### Alle Modelle von Hugging Face

Auf der Seite **Hugging Face** durchsuchst du alle öffentlichen Modelle und siehst mit geschätztem Speicherbedarf, welche auf deinem Rechner laufen. **I'm feeling lucky** zieht ein zufälliges passendes Modell und lässt damit etwas entstehen.

![Alle Modelle von Hugging Face](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### Mehrere Computer

Auf der Seite **Computers** denkt dieser Computer, und andere in deinem Netzwerk erledigen die Arbeit. Installiere die App auch dort, schalte **Let this computer help others** ein und gib den angezeigten Code hier ein. Die Karte zeigt live, wer was tut. Du kannst Computer benennen, Arten von Arbeit zuteilen und einen laufenden Schritt abbrechen und auf einem anderen Computer neu starten.

![Mehrere Computer](images/cluster.png)

### Mit Claude verwenden

**Settings > Connect to Claude** fügt die App als MCP-Server zu Claude Desktop oder Claude Code hinzu. Claude plant, deine lokalen Modelle arbeiten. Die Verbindung ist aus, bis du sie einschaltest.

## Wie Modelle ausgewählt werden

Für jede Aufgabe gibt es genau ein Standardmodell, damit gleiche Anfragen mit denselben Modellen laufen. Unter **Models** kannst du es ändern. Nennst du in der Anfrage ein anderes Modell beim Namen, darf auch dieses verwendet werden.

Die App misst den Speicherbedarf und bietet nur Modelle an, die auf deinen Rechner passen. Pickle-Dateien und fremder Code aus Modell-Repositorys werden nie geladen.

## Speicherplatz

Modelle liegen unter `models/`, Ergebnisse unter `outputs/` im Ordner der App. Mit der Umgebungsvariable `HUGGING_FACE_STUDIO_HOME` verschiebst du beide. Die Seite **Storage** löscht Modelle, die lange nicht benutzt wurden. Die automatische Bereinigung ist aus, bis du sie einschaltest.

## Datenschutz

Das verbundene kluge Modell erhält deine Anfrage, eine Zusammenfassung deiner Hardware, die Modellliste, die gewählte Wissensbasis, Text aus angehängten Dokumenten, die Spalten und ersten Zeilen von Tabellen sowie erkannte Beschriftungen und Transkripte. Auch kleine Vorschaubilder von Fotos und Videos werden gesendet, sofern du das nicht in den Einstellungen abschaltest. Die vollständigen Mediendateien und die lokalen Modelle bleiben auf deinem Rechner. Schlüssel liegen im Schlüsselbund von macOS oder in der Windows-Anmeldeinformationsverwaltung.

Verbundene Computer erhalten nur die Dateien und Prompts der Schritte, die sie ausführen, verschlüsselt über das lokale Netzwerk. Solange die Verbindung zu Claude eingeschaltet ist, kann Claude Ergebnisse lesen und Dateien verwenden, die du nennst.

## Stand

Frühe Version, getestet auf einem Apple M3 mit 16 GB. Installation und Start funktionieren auch unter Windows 11 mit einer NVIDIA GTX 1650 Ti (4 GB); das Installationsskript hat dort die CUDA-Version von PyTorch gewählt. Das Erzeugen von Inhalten unter Windows und mit NVIDIA-Karten ist noch nicht getestet. Die Oberfläche gibt es auf Englisch und Türkisch. Die Zusammenarbeit mehrerer Computer wurde bisher nur mit getrennten Prozessen auf einem Mac getestet.

## Lizenz

Apache-2.0. Jedes Modell hat eine eigene Lizenz; prüfe sie, bevor du Ergebnisse verwendest. Dies ist ein unabhängiges Community-Projekt und steht in keiner Verbindung zu Hugging Face.

*Diese Übersetzung wurde mit KI erstellt. Korrekturen sind willkommen. Maßgeblich ist die [englische Fassung](../README.md).*
