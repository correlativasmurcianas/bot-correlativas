# Runner autoalojado en tu conexión

## Qué es

Un runner autoalojado es un programa pequeño que se instala en tu ordenador o en un equipo tuyo.
GitHub Actions le envía trabajos y ese equipo los ejecuta usando tu conexión a Internet.
El resultado vuelve a GitHub igual que con los equipos gratuitos de GitHub.

Sirve para tres cosas:

- Usar tu dirección de Internet doméstica en las descargas de YouTube.
- Ejecutar herramientas pesadas de OCR, visión, transcripción o modelos de IA sin depender de la CPU limitada de GitHub.
- Evitar las esperas y los límites de los equipos gratuitos de GitHub.

El programa no se instala solo: hay que ejecutarlo en tu equipo. Yo no tengo acceso a tu ordenador.

## Aviso de seguridad importante

Este repositorio es público. GitHub recomienda no usar runners autoalojados en repositorios públicos si
algún workflow se ejecuta con `pull_request`, porque una persona podría abrir un pull request con código
malicioso y ese código se ejecutaría en tu equipo.

Por eso, en este repositorio se aplican estas reglas:

1. **Nunca** se pone un runner autoalojado en workflows con `pull_request` ni en `Guardián CI`.
2. Solo se usan runners autoalojados en workflows manuales (`workflow_dispatch`) o programados
   (`schedule`) que ejecutan código de la rama `main` ya revisada.
3. El runner se instala en una carpeta propia, fuera del repositorio, y mejor con un usuario de Windows
   o de Linux que no tenga tus archivos personales.
4. No se guardan secretos en el equipo más allá de lo que use GitHub Actions. No se comparte el equipo
   con otras tareas mientras el runner esté encendido.
5. Si no lo vas a usar, se para el servicio y se elimina el runner desde GitHub.

Enlace oficial de seguridad:
https://docs.github.com/en/actions/reference/security/secure-use

## Qué necesitas

- Un ordenador que puedas dejar encendido mientras se ejecuta el trabajo.
- Conexión a Internet estable.
- **Recomendado: Linux (Ubuntu) o Ubuntu dentro de WSL2 si tu PC es Windows.**
  Los workflows actuales usan contenedores Linux (`container: ghcr.io/...`). Un runner de Windows normal
  no puede ejecutar esos contenedores Linux. WSL2 es un Ubuntu que funciona dentro de Windows.
- Python 3.11 o superior y Docker si vas a ejecutar los workflows que usan contenedor.
- Disco libre suficiente para modelos y vídeos temporales (conviene tener al menos 20 GB libres).
- Permiso de administrador solo para instalar el servicio y Docker.

## Instalación paso a paso

Los comandos exactos los muestra GitHub después de elegir el sistema operativo. No copies el token en
el repositorio, en un archivo ni en el chat. Ese token caduca en una hora.

1. Entra en el repositorio en GitHub.
2. Ve a **Settings → Actions → Runners**.
3. Pulsa **New self-hosted runner**.
4. Elige **Linux** si vas a usar Linux o WSL2 Ubuntu. Elige **Windows** solo si vas a probar el workflow
   de comprobación, porque los workflows actuales con contenedor Linux no funcionarán en un runner Windows.
5. Abre una terminal en el equipo y sigue los comandos que muestra GitHub. Usa la carpeta
   `actions-runner`, fuera del proyecto.
6. Cuando pida etiquetas, añade `murcia-local`:

   ```bash
   ./config.sh --url https://github.com/correlativasmurcianas/bot-correlativas --token <TOKEN_DE_LA_PAGINA> --labels murcia-local --name PC-Murcia
   ```

   En Windows se usa `config.cmd` con los mismos datos. Si quieres instalar el servicio, abre la consola
   como administrador; GitHub muestra las preguntas exactas durante la configuración.
7. Prueba primero en primer plano:

   ```bash
   ./run.sh
   ```

   En Windows:

   ```powershell
   .\run.cmd
   ```

8. Si funciona, instala y arranca el servicio para que no dependa de la ventana abierta:

   ```bash
   sudo ./svc.sh install
   sudo ./svc.sh start
   sudo ./svc.sh status
   ```

   En Windows, la configuración pregunta si quieres instalarlo como servicio; hay que hacerlo desde una
   consola de administrador.
9. Vuelve a **Settings → Actions → Runners**. Debe aparecer `PC-Murcia` en estado **Idle**.

## Comprobar que funciona

En GitHub, abre **Actions → Comprobar Runner Autoalojado → Run workflow**.
Es un workflow manual que no publica nada y no usa secretos.
Si el runner está conectado, el trabajo termina en verde y muestra el nombre del equipo.
Si no hay runner conectado, el trabajo se queda en **Queued**.

## Si usas Windows con WSL2

1. Instala WSL2 y Ubuntu desde Microsoft Store o con `wsl --install`. Reinicia si lo pide.
2. Abre Ubuntu y actualiza:

   ```bash
   sudo apt update && sudo apt upgrade -y
   sudo apt install -y python3 python3-venv python3-pip git curl docker.io
   sudo usermod -aG docker "$USER"
   ```

3. Cierra y vuelve a abrir Ubuntu para aplicar el grupo `docker`.
4. Instala el runner **dentro de Ubuntu (WSL2)** siguiendo los pasos de GitHub para Linux.
   Así GitHub lo ve como un runner Linux y puede usar contenedores Linux.
5. Deja el PC encendido y con WSL2 activo cuando quieras ejecutar tareas. Si WSL2 se apaga, el runner
   aparece desconectado.

## Cambiar un workflow para usar el runner

Solo se hace cuando la prueba anterior esté en verde y con una rama + PR. Ejemplo:

```yaml
runs-on: [self-hosted, linux, murcia-local]
```

No se cambian los workflows de `pull_request`, `Guardián CI` ni los que validan código de PRs.
Primero se cambia un workflow manual de bajo riesgo, se prueba con `dry_run` si existe, y después se
valora el resto.

## Parar y quitar el runner

- Parar el servicio en Linux: `sudo ./svc.sh stop`.
- En Windows: detén el servicio desde **Servicios** o con `Stop-Service`.
- Eliminar el runner: en GitHub, **Settings → Actions → Runners → PC-Murcia → Remove**, y en la carpeta
  del runner ejecuta `./config.sh remove --token <TOKEN_DE_LA_PAGINA>`.

## Para las herramientas pesadas

Con el runner en tu equipo puedes usar librerías que necesitan modelos grandes y mucha memoria sin
depender de los minutos gratuitos de GitHub. No hace falta instalarlas todas a la vez. Primero se instala
el runner y se prueba un proceso; después se añade una herramienta de respaldo en una rama + PR y se mide
su tiempo, RAM y disco antes de activarla.

El alojamiento online gratuito no tiene una opción fiable para trabajos pesados 24 horas. Las opciones
gratuitas de notebooks (por ejemplo, Google Colab o Kaggle) sirven para probar modelos, pero no para
producción continua ni para guardar secretos. Para producción fiable y gratuita, lo mejor es este runner
en tu equipo.
