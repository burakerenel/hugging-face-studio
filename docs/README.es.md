# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · Español · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**Di lo que quieres y tu ordenador lo hace.**

Un modelo inteligente (Claude, GPT o Gemini) planifica el trabajo y escribe los prompts. Modelos pequeños y abiertos de Hugging Face, elegidos según tu hardware, lo realizan en tu propio equipo. Tras la instalación, todo se hace desde la aplicación.

![Explore](images/explore.png)

## Qué puedes hacer

- **Crear:** imágenes, vídeo, música, locuciones, modelos 3D
- **Entender:** fotos, grabaciones, documentos, tablas
- **Combinar:** dibujar, recortar y pasar a 3D en una sola frase
- **Explorar:** más de 50 flujos listos que se inician con un clic

## Ejemplo

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

Canción generada con IA a partir de estas dos frases:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## Instalación

Necesitas Python 3.11 a 3.14, Git y conexión a internet.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

El instalador crea `.venv` y elige la versión CUDA de PyTorch si encuentra una tarjeta NVIDIA. Apple Silicon usa Metal. Los demás equipos usan el procesador, que es lento.

## Primeros pasos

1. Abre **Settings** y conecta una cuenta: inicia sesión en el navegador (Claude Console, ChatGPT, OpenRouter) o usa una clave de API (también Gemini, Grok, Z.ai). El proveedor puede cobrar por el uso. + Ollama, LM Studio.
2. Escribe lo que quieres en **Create** o elige un ejemplo en **Explore**.
3. Pulsa **Start**. Los modelos necesarios se descargan solos la primera vez.
4. Sigue el avance en **Processes** y guarda el resultado.

![Processes](images/process.png)

## Las páginas

- **Create:** escribe o habla, adjunta archivos y elige el modelo inteligente
- **Explore:** flujos listos y los tuyos, escritos con tus palabras
- **Processes:** el prompt, el modelo y el resultado de cada paso
- **Personas:** voces y personajes. Clona solo voces para las que tengas permiso
- **Knowledge:** información y reglas que se aplican siempre
- **Models:** el modelo estándar de cada tarea
- **Tokens:** consumo y coste estimado
- **Storage** y **System:** liberar espacio y ver la carga del equipo en directo

## Y además

### Todos los modelos de Hugging Face

En la página **Hugging Face** puedes buscar entre todos los modelos públicos y ver cuáles funcionan en tu equipo, con la memoria estimada. **I'm feeling lucky** elige al azar un modelo adecuado y crea algo con él.

![Todos los modelos de Hugging Face](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### Varios ordenadores

En la página **Computers**, este ordenador piensa y los demás de tu red hacen el trabajo. Instala la aplicación también en el otro, activa **Let this computer help others** y escribe aquí el código que aparece. El mapa muestra en directo qué hace cada uno. Puedes ponerles nombre, repartir tipos de trabajo e interrumpir un paso para reiniciarlo en otro ordenador.

![Varios ordenadores](images/cluster.png)

### Usarlo desde Claude

**Settings > Connect to Claude** añade la aplicación como servidor MCP a Claude Desktop o Claude Code. Claude planifica y tus modelos locales trabajan. Está desactivado hasta que lo actives.

## Cómo se eligen los modelos

Cada tarea tiene un único modelo estándar, así la misma petición usa siempre los mismos modelos. Puedes cambiarlo en **Models**. Si nombras otro modelo en tu petición, también podrá usarse.

La aplicación mide la memoria necesaria y solo ofrece modelos que caben en tu equipo. Nunca se cargan archivos pickle ni código propio de los repositorios de modelos.

## Almacenamiento

Los modelos están en `models/` y los resultados en `outputs/`, dentro de la carpeta de la aplicación. La variable de entorno `HUGGING_FACE_STUDIO_HOME` cambia la ubicación de ambos. La página **Storage** borra los modelos que llevan tiempo sin usarse. La limpieza automática está desactivada hasta que la actives.

## Privacidad

El modelo inteligente que conectes recibe tu petición, un resumen de tu hardware, la lista de modelos, la base de conocimiento elegida, el texto de los documentos adjuntos, las columnas y primeras filas de las tablas, y las etiquetas y transcripciones obtenidas. También se envían pequeñas vistas previas de fotos y vídeos, salvo que lo desactives en los ajustes. Los archivos multimedia completos y los modelos locales permanecen en tu equipo. Las claves se guardan en el Llavero de macOS o en el Administrador de credenciales de Windows.

Los ordenadores conectados solo reciben los archivos y prompts de los pasos que realizan, cifrados y por la red local. Mientras la conexión con Claude esté activa, Claude puede leer los resultados y usar los archivos que indiques.

## Estado

Versión temprana, probada en un Apple M3 con 16 GB. La instalación y el arranque también funcionan en Windows 11 con una NVIDIA GTX 1650 Ti (4 GB), donde el instalador eligió la versión CUDA de PyTorch. La generación en Windows y con tarjetas NVIDIA aún no se ha probado. La interfaz está en inglés y turco. El trabajo con varios ordenadores solo se ha probado por ahora entre procesos separados de un mismo Mac.

## Licencia

Apache-2.0. Cada modelo tiene su propia licencia; consúltala antes de usar los resultados. Este es un proyecto comunitario independiente, sin relación con Hugging Face.

*Traducción hecha con IA. Se agradecen las correcciones. La versión de referencia es la [inglesa](../README.md).*
