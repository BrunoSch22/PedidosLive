# Pedidos LIVE 🎸

Panel local para gestionar pedidos musicales durante un TikTok LIVE. Recibe comentarios públicos, identifica solicitudes de canciones o artistas y organiza una cola que el músico puede gestionar mientras toca.

## Qué hace

- Conecta con un LIVE de TikTok mediante la biblioteca no oficial TikTokLive.
- Detecta pedidos en español con reglas y similitud de texto, incluso con errores de escritura. No requiere un repertorio previo.
- Agrupa solicitudes y cuenta personas distintas por pedido. Muestra el nombre visible cuando está disponible.
- Permite agregar pedidos manualmente, revisar casos ambiguos y marcar pedidos como tocados o descartados.
- Ofrece un overlay local para una fuente de navegador y búsquedas de canciones o artistas en CustomsForge.
- Integra Gemini de forma opcional para revisar comentarios ambiguos. El detector local sigue funcionando sin IA.

## Cómo ejecutarlo en Windows

1. Instalá [Python 3.10 o superior](https://www.python.org/downloads/windows/) y marcá **Add Python to PATH** durante la instalación.
2. Descargá el repositorio con **Code → Download ZIP** y extraé todo el contenido, o clonalo con Git.
3. Abrí **Iniciar.bat**. La primera vez instala las dependencias y necesita Internet. Después abre el panel en el navegador y deja la app en la bandeja de Windows.
4. Iniciá tu transmisión en TikTok Live Studio, ingresá tu usuario de TikTok y pulsá **Conectar LIVE**.
5. Al terminar, desconectá el LIVE. Podés cerrar la aplicación desde el panel o desde el icono de la bandeja.

El panel está disponible en [http://127.0.0.1:8765](http://127.0.0.1:8765). Cerrar la pestaña no detiene la aplicación. El overlay está en `/overlay` y se puede agregar como fuente de navegador si el programa de transmisión lo admite.

## Gemini opcional

El panel permite configurar una clave desde **Configurar IA** y activar o desactivar **Usar IA** durante la sesión. Si hay una clave guardada, la app intenta activar la IA al iniciar. Sin clave, funciona con el detector local.

Creá tu propia clave en [Google AI Studio](https://aistudio.google.com/). Si buscás usar el nivel gratuito, comprobá allí los límites y la facturación de tu proyecto antes de configurar la clave. La app no puede verificar la facturación ni garantizar costo cero. No compartas tu clave ni la agregues al repositorio. Al usar IA se envían a Google el texto del comentario y hasta dos comentarios previos de la misma persona. Los errores o límites de cuota dejan los casos pendientes para revisión.

## Diseño

```mermaid
flowchart LR
    A[TikTok LIVE] --> B[Lector TikTokLive]
    B --> C[Detector local]
    C --> D[Cola y revisión]
    C --> E[Gemini opcional]
    E --> D
    D --> F[SQLite local]
    D --> G[Panel web y overlay]
```

El backend está escrito en Python y sirve la interfaz HTML, CSS y JavaScript desde el equipo local. SQLite guarda las sesiones en la carpeta `datos/`, creada al ejecutar la app. Las correcciones y alias son opcionales y se pueden editar desde el panel.

## Desarrollo y pruebas

Desde PowerShell, con las dependencias instaladas:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
```

Para las pruebas de interfaz, si tenés Node.js instalado, ejecutá `node test_ui.cjs`. Los tests usan datos de ejemplo y no requieren conectarse a TikTok o Gemini.

## Limitaciones

TikTokLive es una integración no oficial y puede dejar de funcionar si TikTok cambia su servicio o restringe conexiones. La disponibilidad depende del LIVE y de la red. El reconocimiento puede cometer errores, especialmente con títulos desconocidos, abreviaturas o varios pedidos en un comentario. La revisión manual permite corregirlos.

Los datos de sesiones y las claves locales quedan fuera del repositorio. Revisá el contenido antes de compartir capturas o exportaciones del panel.
