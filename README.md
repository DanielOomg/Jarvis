# Jarvis — Asistente de Voz Personal en Español para Windows

## Descargar e instalar (Windows)

- [⬇ Descargar instalador Jarvis-Setup.exe (v5.5.0)](https://github.com/DanielOomg/Jarvis/releases/latest/download/Jarvis-Setup.exe)
- [Ver todas las versiones en Releases](https://github.com/DanielOomg/Jarvis/releases)

1. Descarga **`Jarvis-Setup.exe`** desde el enlace de arriba.
2. Ejecuta el instalador (se instala en `%APPDATA%\Jarvis`, es decir `AppData\Roaming\Jarvis`, sin permisos de administrador).
3. Abre **Jarvis** desde el Menú Inicio o el acceso directo del escritorio.

> El instalador viene limpio: no incluye claves API ni voces preguardadas. Funciona desde el primer momento con comandos locales y voz estándar de Windows, y puedes conectar opcionalmente tu IA local o tu propia clave API en **Ajustes e IA**.

## Carpetas del proyecto

- `src/` contiene el código del asistente.
- `assets/` contiene el icono usado al compilar.
- `scripts/`, `packaging/` y `requirements/` contienen las herramientas de instalación y compilación.
- `tests/` contiene las pruebas automatizadas.
- `dist/` y `build/` se generan localmente al compilar. El instalador listo para usar está disponible en [GitHub Releases](https://github.com/DanielOomg/Jarvis/releases).
- `data/` se crea localmente al ejecutar desde el código para guardar tus ajustes y memoria personal (no se sube al repositorio).
- `.venv/` contiene las dependencias de Python.

Para usar Jarvis sin compilar, descarga el instalador desde [Releases](https://github.com/DanielOomg/Jarvis/releases/latest/download/Jarvis-Setup.exe) o ejecútalo desde el código con `scripts/iniciar_asistente.bat`.

**Jarvis** es tu asistente de escritorio personal en español con interfaz moderna estilo oscuro (inspirada en Opera GX), personalidad cercana, **saludo automático por voz al abrir la app**, soporte de **IA Local sin necesidad de API key** (modelo `.gguf` integrado, **Ollama** o **LM Studio / servidor local**) además de **APIs opcionales en la nube** (**Groq**, **OpenRouter**, **Google Gemini** y **DeepSeek**), control total de **Opera GX**, apertura de **todas las aplicaciones de tu PC** (incluyendo Minecraft y Minecraft Launcher), manejo de **carpetas y discos**, **chats por voz** y **cámara de Windows**.

---

## Instalación con 1 clic

1. Asegúrate de tener **Python 3.10 o superior** (compatible con Python 3.13 en Windows, sin necesitar PyAudio).
2. Haz doble clic en **`scripts/instalar_y_ejecutar.bat`**:
   - Crea automáticamente el entorno virtual `.venv`.
   - Instala `SpeechRecognition`, `sounddevice`, `numpy` y `edge-tts`.
   - Abre la ventana de escritorio de **Jarvis**.
3. Para abrirlo cada día sin consola negra, haz doble clic en **`scripts/iniciar_asistente.bat`**.

> Sin internet o sin API key, la interfaz gráfica, los comandos locales por texto/voz y la voz offline de Windows (**Windows SAPI**) siguen funcionando sin problema.

---

## Inteligencia Artificial: Local (sin API key) o en la nube (opcional)

En la pestaña **Ajustes e IA** puedes usar **IA local 100% gratis y sin clave API**, o conectar opcionalmente un proveedor en la nube:

### Opciones de IA Local (sin API key)

| Proveedor | Requisitos | Cómo empezar |
| :--- | :--- | :--- |
| **IA Local integrada** *(Por defecto)* | Ninguna clave API | Selecciona un archivo `.gguf` (o pulsa **⬇ Descargar modelo local** en Ajustes) o simplemente abre **Ollama** en tu PC — Jarvis lo detecta automáticamente. |
| **Ollama** | [ollama.com/download](https://ollama.com/download) | Instala Ollama, descarga un modelo (ej. `ollama pull qwen2.5:3b`) y pulsa **↻ Detectar modelos** en Jarvis. |
| **Servidor IA local** | [LM Studio](https://lmstudio.ai) o `llama.cpp` | Activa el servidor local OpenAI-compatible (por defecto `http://127.0.0.1:1234/v1`) y pulsa **↻ Detectar modelos**. |

### Opciones de IA en la nube (opcionales)

Si prefieres no ejecutar modelos en tu PC, puedes conectar cualquiera de estas APIs en la nube pegando tu clave y haciendo clic en **Probar conexión IA**:

| Proveedor | Coste | Modelo por defecto | Obtener clave | Variable de entorno opcional |
| :--- | :--- | :--- | :--- | :--- |
| **Groq** | Gratis, sin tarjeta | `openai/gpt-oss-20b` | [console.groq.com/keys](https://console.groq.com/keys) | `GROQ_API_KEY` |
| **OpenRouter** | Gratis, sin tarjeta | `openrouter/free` | [openrouter.ai/keys](https://openrouter.ai/keys) | `OPENROUTER_API_KEY` |
| **Google Gemini (AI Studio)** | Gratis | `gemini-3.5-flash-lite` | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | `GEMINI_API_KEY` |
| **DeepSeek API** *(opcional)* | Requiere saldo | `deepseek-chat` | [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) | `DEEPSEEK_API_KEY` |

Desde la ventana de Jarvis tienes botones directos para abrir la carpeta de modelos, descargar modelos locales o abrir la página del proveedor seleccionado, el selector automático de modelos y el botón **Probar conexión IA**. Si prefieres desactivar la IA por completo, apaga **Activar Inteligencia Artificial** y Jarvis funcionará en modo comandos rápidos local.

---

## Modos desde consola

```powershell
# Abrir aplicación gráfica de escritorio (modo predeterminado)
python src/main.py

# Diagnóstico completo (proveedor de IA, Opera GX, discos/carpetas, apps, voz, micrófono y los 8 permisos)
python src/main.py --check

# Ejecutar un comando puntual
python src/main.py --cmd "qué hora es"
python src/main.py --cmd "abre Opera GX"
python src/main.py --cmd "abre la carpeta AppData"

# Modo consola interactivo (añade --voice para hablar y escuchar respuestas)
python src/main.py --cli
python src/main.py --cli --voice
```

### Crear Jarvis.exe

Ejecuta `scripts/crear_exe.bat` para generar `dist/Jarvis.exe`. Para reconstruirlo automáticamente tras cada cambio en el código o los recursos, ejecuta `scripts/crear_exe.bat --watch` y deja esa ventana abierta. Cierra Jarvis antes de reconstruir para que Windows no bloquee el ejecutable.

---

## Personalización, voz y permisos

Toda la configuración se guarda automáticamente en `data/config.json` al ejecutar desde el código o en `dist/data/config.json` desde el `.exe`, desde la pestaña **Personalización, IA y Permisos**:

- **Saludo automático al iniciar:** cada vez que abres la aplicación, Jarvis te da la bienvenida de forma natural según la hora del día (personalizada con tu nombre si lo escribiste en `USER.md`) tanto en el historial del chat como **por voz** mediante el motor TTS configurado. Puedes activarlo o desactivarlo en **Ajustes e IA → Identidad y activación → Saludar al abrir la aplicación** (`greet_on_startup`).
- **Nombre y activación por voz:** por defecto se llama **Jarvis** (`jarvis`, `oye jarvis`, `hola jarvis`, `ei jarvis`), con tolerancia automática a variaciones fonéticas del dictado en español y **ventana de seguimiento** tras cada orden para hablarle de forma natural sin repetir su nombre todo el tiempo.
- **Voz natural en español:** voz masculina natural por defecto (`es-MX-JorgeNeural` con Edge Neural) o **Windows SAPI** offline, con selector de voces y botón **Probar voz**.
- **Perfil de voz:** importa 1–2 minutos de audio limpio con autorización. Gemini analiza la transcripción y la forma de hablar; el estilo se aplica a las respuestas. Para clonar el timbre con ElevenLabs, configura la clave API y confirma el envío. La voz se crea en tu cuenta y Jarvis guarda aquí su identificador. Sin ese servicio, usa el TTS estándar de Windows/Edge.
- **Navegador preferido:** **Opera GX** por defecto, con soporte para Google Chrome, Microsoft Edge, Brave, Firefox o el predeterminado del sistema.
- **9 Permisos granulares independientes:**
  1. `Abrir aplicaciones` (`open_apps`)
  2. `Cerrar aplicaciones` (`close_apps`)
  3. `Carpetas y mover archivos` (`files_and_folders`)
  4. `Navegación web` (`browser_navigation`)
  5. `Búsqueda en internet` (`web_search`)
  6. `Chats, panel lateral y mensajes` (`chat_and_messaging`)
  7. `Cámara: fotos y video` (`camera_control`)
  8. `Controles del sistema` (`system_controls`)
  9. `Ver y analizar mi pantalla` (`screen_vision`, desactivado por defecto por privacidad)
- **Apps, Carpetas y Favoritos:** explora todas las aplicaciones detectadas en Windows, añade alias rápidos para apps (`.exe`), alias de carpetas personalizadas (ej. `"mods"`) y sitios web favoritos.

---

## Novedades de productividad y escritorio

- **Bandeja del sistema, atajo global y Mini-HUD flotante:** Jarvis se minimiza a la bandeja de Windows (`minimize_to_tray`) con menú rápido (*Mostrar/Ocultar*, *Hablar ahora*, *Mini-HUD*, *Salir*), responde al atajo global **`Ctrl+Alt+Espacio`** (`global_hotkey`) desde cualquier app y ofrece un **Mini-HUD flotante** compacto y siempre visible.
- **Visión de pantalla (`screen_vision`):** 9.º permiso granular (desactivado por defecto) para capturar y analizar tu pantalla o ventana activa con proveedores multimodales (Gemini, OpenRouter, Groq, Ollama o servidor local).
- **Streaming de IA → TTS frase por frase:** las respuestas de IA se reproducen por voz a medida que se generan (`streaming_tts_enabled`), reduciendo la latencia percibida y respetando la interrupción instantánea (`Esc`).
- **STT 100% local opcional (Whisper):** elige entre `google`, `local` o `auto` (`stt_engine`) con soporte para **`faster-whisper`** y **`whisper.cpp`** (`data/models/whisper/`) para dictado sin internet.
- **Herramientas diarias nativas de Windows:** portapapeles inteligente (leer, resumir, traducir, corregir, explicar), temporizadores/alarmas/Pomodoro con notificaciones de Windows, control de brillo, captura de pantalla, estado del PC (CPU, RAM, disco C:, batería), clima (`wttr.in` sin API key) y **modo dictado** manos libres en la ventana activa.
- **Auto-actualizador desde GitHub Releases:** comprueba nuevas versiones al iniciar (`check_updates_on_startup`) o bajo demanda desde Ajustes o por voz, y descarga el instalador oficial `Jarvis-Setup.exe`.

## Estructura del proyecto

- `src/`: aplicación y módulos de Jarvis.
- `tests/`: pruebas automatizadas.
- `assets/`: icono y recursos visuales.
- `scripts/`: instalación, lanzamiento y compilación.
- `packaging/`: configuración de PyInstaller.
- `requirements/`: dependencias.
- `data/`: configuración y datos locales al ejecutar desde el código.
- `dist/data/`: configuración, memoria, historial y perfiles locales del `.exe`.

### Instalador de Windows

`scripts/crear_instalador.bat` genera `dist/Jarvis-Setup.exe` con Inno Setup 6. Instala Jarvis para el usuario actual bajo `%APPDATA%\Jarvis` (`AppData\Roaming\Jarvis`); no requiere permisos de administrador. El instalador no incluye las claves API ni los audios/perfiles personales. Cada PC crea su propia carpeta `data` al lado de `Jarvis.exe`. Para crear el instalador, instala Inno Setup 6 y luego ejecuta el `.bat`.
- `build/` y `dist/`: archivos generados por PyInstaller y ejecutable final.

---

## Ejemplos de comandos en español

### Aplicaciones y juegos (Win32, Menú Inicio y Microsoft Store)
- *"Jarvis, abre Opera GX"*
- *"Jarvis, abre Minecraft"* / *"abre el launcher de Minecraft"*
- *"Abre Spotify"* / *"Abre Discord"* / *"Abre calculadora"* / *"Cierra bloc de notas"*
- *"Qué aplicaciones tienes"*

### Carpetas y mover archivos entre discos
- *"Abre la carpeta AppData"* / *"Abre Descargas"* / *"Abre Documentos"* / *"Abre el disco D"*
- *"Mueve la carpeta fotos al escritorio"*
- *"Mueve la carpeta proyectos de Descargas al disco D"*

### Opera GX, panel lateral, links y scroll suave
- *"Entra a YouTube en Opera GX"* / *"Abre Twitch en Chrome"*
- *"Busca recetas rápidas en Google"* / *"Busca música lo-fi en YouTube"*
- *"Pínchale al primer link"* / *"Pincha el segundo enlace"* / *"Abre el tercer resultado"* / *"Anda al cuarto link"*
- *"Baja de poquito"* / *"Baja un poco más"* / *"Sube un poco"*
- *"Nueva pestaña"* / *"Cierra pestaña"* / *"Pestaña siguiente"* / *"Recarga"* / *"Volver atrás"*

### Chats, panel lateral de Opera GX y mensajes
- *"Abre WhatsApp en el panel lateral de Opera"* / *"Pasa a Discord en Opera"* / *"Abre Instagram desde el panel lateral"*
- *"Anda al chat Valle Lucky"* / *"Busca el chat Valle Lucky en WhatsApp"*
- *"Dile hola, ¿cómo te va?"* / *"Comenta qué buen video en Instagram"*

### Cámara de Windows y controles del sistema
- *"Abre la cámara"* / *"Abre la cámara y graba"* / *"Graba un video"* / *"Toma una foto"* / *"Detén la grabación"*
- *"Sube el volumen"* / *"Baja el volumen"* / *"Silencia"* / *"Pausa"* / *"Siguiente canción"*
- *"Apaga el PC"* / *"Reinicia el PC"* / *"Suspende el PC"* / *"Cancela el apagado"*
- *"¿Qué hora es?"* / *"¿Qué fecha es?"* / *"Ayuda"*

### Memoria, aprendizaje y costumbres por voz
- *"Jarvis, cuando te diga modo estudio abre Notion y música lo-fi"*
- *"Jarvis, cuando diga modo gamer abre Minecraft y Discord"*
- *"Jarvis, recuerda que mi carpeta de mods está en D:\Mods"*
- *"¿Qué recuerdas?"* / *"¿Qué has aprendido?"*
- *"Olvida modo estudio"* / *"Borra de tu memoria carpeta de mods"*

### Visión de pantalla, productividad, dictado y actualizaciones
- *"Mira mi pantalla"* / *"¿Qué es este error en mi pantalla?"* / *"Resume lo que estoy viendo"*
- *"Lee el portapapeles"* / *"Resume lo que copié"* / *"Traduce el portapapeles al inglés"* / *"Corrige lo que tengo copiado"*
- *"Pon un temporizador de 15 minutos"* / *"Alarma a las 18:30"* / *"Inicia pomodoro"* / *"¿Cuánto falta del temporizador?"* / *"Cancela el temporizador"*
- *"Sube el brillo"* / *"Pon el brillo al 50%"* / *"Toma una captura de pantalla"* / *"Estado del PC"* / *"¿Qué clima hace en Madrid?"*
- *"Modo dictado"* / *"Dicta hola, ¿cómo estás?"* / *"Terminar dictado"*
- *"Abre el mini HUD"* / *"Minimiza a la bandeja"* / *"Busca actualizaciones"*

---

## Dónde se guarda todo (almacenamiento 100% local)

Toda la personalización, lo que Jarvis aprende de ti y el historial de conversaciones se guardan localmente dentro de la carpeta **`Jarvis`** (sin subir tu historial ni reglas a servidores externos):

- **`data/config.json`** (o **`dist/data/config.json`**): nombre del asistente, palabras clave, navegador preferido, voz, permisos granulares, alias y proveedor de IA.
- **`jarvis_memory.json`**: frases/reglas enseñadas (*"cuando te diga X haz Y"*), recuerdos personales y costumbres detectadas (incluyendo aprendizaje automático cuando corriges a Jarvis).
- **`jarvis_history.db`**: base de datos SQLite ligera con el historial de interacciones para mantener contexto entre sesiones.

También puedes ver, enseñar, eliminar reglas/recuerdos o abrir directamente la carpeta de datos desde la pestaña **Apps, Carpetas y Favoritos** → **Memoria aprendida y almacenamiento local**.

---

## Atajos en la ventana de escritorio

- **`Ctrl+Alt+Espacio`** *(atajo global configurable)*: abre el **Mini-HUD** y activa la escucha desde cualquier ventana de Windows.
- **`Barra espaciadora`**: activa **Hablar** (cuando no estás escribiendo en un campo de texto o sobre un botón/switch enfocado).
- **`Esc`**: detiene la voz de salida al instante.
- **`Escucha continua (palabra clave)`**: activa el modo manos libres con detección de eco (no se dispara mientras Jarvis habla) y ventana de seguimiento conversacional.
# Aprendizaje de referencias web

Puedes decirle a Jarvis «investiga y aprende sobre Marte» para guardar extractos y enlaces de Wikipedia en español. Necesita conexión a internet y el permiso de búsqueda web activado.

También puedes decir «explica lo aprendido sobre Marte», «fuentes de lo aprendido sobre Marte», «qué aprendiste de internet» u «olvida lo aprendido sobre Marte».

Al volver a mencionar un tema guardado en una conversación con la IA, Jarvis intenta actualizar en segundo plano las referencias que tengan más de siete días. La actualización reemplaza los extractos de ese tema cuando la consulta tiene éxito. La memoria se guarda localmente en `data/jarvis_memory.json`.

Este aprendizaje guarda referencias para las conversaciones. No modifica el código ni entrena el modelo de IA.

---

## Licencia

Este proyecto está bajo la licencia **MIT**. Consulta el archivo [LICENSE](LICENSE) para más detalles.
