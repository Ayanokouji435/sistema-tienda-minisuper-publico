# Instalación y primer arranque — Sistema Tienda MiniSuper

Esta guía deja la aplicación de escritorio funcionando en Windows 10/11, con
SQL Server en Docker y una base **solo de esquema**. No incluye productos,
ventas, compras, clientes ni empleados de ejemplo: esos datos los captura el
dueño de la tienda.

> La aplicación se abre como ventana nativa (pywebview/WebView2), no en el
> navegador. Al iniciar, la ventana ocupa toda la pantalla.

## Instalar con el asistente de Windows

1. Descarga [MiniSuper-Instalador.exe](https://github.com/Ayanokouji435/sistema-tienda-minisuper-publico/releases/latest/download/MiniSuper-Instalador.exe). Requiere Windows x64, virtualización para WSL 2 e internet para la primera instalación.
2. Abre **MiniSuper-Instalador.exe** y pulsa **Instalar**. El asistente elige la carpeta, descarga los componentes que falten y comprueba las descargas antes de ejecutarlas. Autoriza los cambios que solicite Windows. Si se necesita un reinicio, conserva el archivo en su carpeta y vuelve a iniciar sesión con la misma cuenta. Si el asistente no se reanuda, abre otra vez el archivo. Revisa las condiciones de Docker Desktop si aparecen.
3. En una tienda nueva, el instalador prepara Docker Desktop y SQL Server Express y abre **Personaliza tu tienda**. Escribe el nombre, añade un subtítulo opcional y si lo deseas, elige un logo PNG o WebP con fondo transparente de hasta 2 MB. Sin logo se muestra el nombre y el subtítulo opcional. El logo principal aparece en el menú y los tickets. Puedes elegir un segundo logo para el acceso, los PDF y el resumen de Excel. Si solo eliges el principal, se usa en ambos lugares.
4. Pulsa **Continuar** y crea la cuenta del dueño con su nombre, usuario y contraseña de al menos 10 caracteres. Pulsa **Continuar**. En **Usuarios adicionales**, pulsa **Agregar usuario**, escribe sus datos y elige su rol. Puedes agregar varias cuentas o dejar la lista vacía. Pulsa **Guardar y terminar**. Si cierras el asistente antes de terminar o instalas en modo silencioso, podrás completarlo al abrir Sistema Tienda MiniSuper. Las actualizaciones conservan la cuenta y la identidad de la tienda.
5. Espera mientras se comprueba la tienda. Cuando esté lista, pulsa **Finalizar** e inicia sesión. Si aparece un error, revisa los avisos de Windows y Docker Desktop y pulsa **Reintentar**. Para volver a entrar, usa el acceso **Sistema Tienda MiniSuper** del Escritorio o de Inicio.

La configuración local, facturas y respaldos se guardan bajo `%LOCALAPPDATA%\MiniSuper\Datos`. SQL Server guarda las tablas en el volumen de Docker `minisuper-instalado_sqlserver_data` y escucha en `127.0.0.1:14339`. Si el puerto ya está ocupado al crear una tienda, se selecciona otro automáticamente. En cada apertura se comprueba Docker y se inicia SQL Server si hace falta.

### Generar el instalador desde VS Code

Instala Python, Node.js e Inno Setup 6 y prepara el entorno de compilación:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "pip>=26.2"
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt pyinstaller
```

En **Terminal → Ejecutar tarea**, selecciona **Sistema Tienda MiniSuper: Generar instalador de Windows**. La terminal muestra el progreso de compilación y la ubicación de `dist\instalador\MiniSuper-Instalador.exe`. Ejecuta **Sistema Tienda MiniSuper: Abrir instalador de Windows** para probarlo.

### Actualizaciones del programa

La versión 1.0.3 y las siguientes consultan el canal estable de GitHub al abrir el programa y cada seis horas. El programa comprueba la firma del manifiesto, la versión, el tamaño y el SHA-256 del instalador. Una descarga incompleta o que no supere la verificación se descarta. El dueño decide cuándo pulsar **Instalar actualización**. Al confirmar se cierra la ventana y se abre el instalador de Windows. Guarda tu trabajo y realiza un respaldo antes de hacerlo.

### Firmar y publicar desde el equipo del editor

Para distribuir el instalador desde GitHub, elige un certificado público de **firma de código para Windows** compatible con Microsoft SignTool y con el almacén personal de certificados de Windows. Pregunta al proveedor si su dispositivo USB o su servicio en la nube incluye un controlador que permita firmar con SignTool seleccionando el certificado por su huella. Esta automatización requiere esa compatibilidad.

1. Completa la validación de identidad del proveedor. Instala su controlador y conecta el dispositivo o inicia sesión en su servicio. El certificado debe aparecer en **Personal → Certificados** del usuario o del equipo, con acceso a su clave privada.
2. Usa la cuenta de Windows del editor que tiene la clave del canal en `%LOCALAPPDATA%\MiniSuper-Publicacion\editor.dpapi`. La aplicación comprueba ese canal con `desktop/editor.pub`. Conserva ambas claves al renovar el certificado de Windows.
3. En un equipo de compilación nuevo instala las herramientas de firma del SDK de Windows, Inno Setup 6 y GitHub CLI. Ejecuta `gh auth login` con una cuenta autorizada para el repositorio. Después de preparar el entorno de compilación, ejecuta `.\.venv\Scripts\python.exe -m pip install -r scripts\requirements-publicacion.txt`.
4. En VS Code abre **Terminal → Ejecutar tarea** y selecciona **Sistema Tienda MiniSuper: Comprobar firma de Windows**. Si hay un único certificado válido se selecciona automáticamente. Si el proveedor solicita un PIN o una aprobación, introdúcelo únicamente en su ventana.

| Tarea de VS Code | Comando desde la raíz | Resultado |
| --- | --- | --- |
| Comprobar firma de Windows | `.\desktop\build.bat --comprobar` | Comprueba herramientas, acceso a GitHub, clave del canal y certificado. |
| Generar instalador firmado | `.\desktop\build.bat --firmar` | Deja el paquete en `dist\firmados\vX.Y.Z-huella\` sin subir archivos. |
| Firmar y publicar en GitHub | `.\desktop\build.bat --publicar` | Compila, firma, sube un borrador y lo publica como versión estable una vez verificado. |

La compilación local habitual con `.\desktop\build.bat` sigue disponible sin certificado. Para publicar, ejecuta directamente la última tarea. No hace falta ejecutar antes la de generación firmada.

**Si hay varios certificados**, en PowerShell consulta las huellas y elige la del editor para esa sesión. La huella identifica el certificado. La firma del archivo y el sello de tiempo usan SHA-256.

```powershell
Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert |
    Select-Object Subject, Thumbprint, NotAfter
$env:MINISUPER_CERT_SHA1 = 'HUELLA_DE_40_CARACTERES'
.\desktop\build.bat --comprobar
```

Ejecuta el comando de firma en esa misma terminal. Evita copiar PIN, claves privadas o archivos de certificados al repositorio.

**Antes de publicar**, comprueba que la versión de la API en `backend/app.py`, la de `frontend/package.json` y su archivo de bloqueo, y la de `desktop/installer.iss` coincidan. Usa una versión superior a la estable, comprueba el manual y sube los cambios a `main`. El comando de publicación exige que el árbol esté limpio y coincida con `main` en GitHub. Crea la etiqueta al publicar y rechaza etiquetas existentes.

La automatización firma `MiniSuper.exe` antes de empaquetarlo. Inno Setup llama a la misma herramienta para firmar el desinstalador y el instalador. Cada firma debe superar la verificación de Windows, corresponder al editor seleccionado e incluir un sello de tiempo RFC 3161. Después se firma el manifiesto de actualización sobre el instalador definitivo.

GitHub recibe `MiniSuper-Instalador.exe`, `actualizacion.json` y `Manual_Usuario_MiniSuper.pdf`. Si falla la carga o alguna huella SHA-256 difiere, revisa el borrador en GitHub antes de volver a publicar. La herramienta no reemplaza una versión estable existente.

## Instalación manual desde el código fuente

## 1. Lo que necesitas

| Componente | Versión recomendada | Para qué |
|---|---|---|
| Windows | 10/11 de 64 bits | Sistema operativo |
| Docker Desktop | Última estable, con WSL 2 | Ejecutar SQL Server |
| Python | 3.11 o superior | Backend y lanzador |
| Node.js | 20 LTS o superior | Compilar la interfaz |
| Microsoft ODBC Driver 18 for SQL Server | 18.x | Conexión Python ↔ SQL Server |
| WebView2 Runtime | Última | Motor de la ventana nativa |

Descargas oficiales:

- Docker Desktop: <https://www.docker.com/products/docker-desktop/>
- Python: <https://www.python.org/downloads/windows/> (marca *Add Python to PATH*)
- Node.js: <https://nodejs.org/en/download>
- ODBC Driver 18: <https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server>
- WebView2: <https://developer.microsoft.com/microsoft-edge/webview2/>

Comprueba las herramientas en PowerShell:

```powershell
docker --version
docker compose version
python --version
node --version
npm --version
```

Si Docker no abre, inicia Docker Desktop y espera a que diga **Engine running**.

## 2. Preparar el proyecto

1. Descarga o clona la carpeta del proyecto y ábrela en VS Code.
2. Copia el archivo de ejemplo:

   ```powershell
   Copy-Item .env.example .env
   ```

3. Edita `.env` con un editor. Ejemplo:

   ```dotenv
   DB_SERVER=127.0.0.1,1433
   DB_NAME=Gestion_completa_2
   DB_USER=sa
   DB_PASS=MiniSuper_2026!CambiaEstaClave
   JWT_SECRET=pega-aqui-una-cadena-larga-y-aleatoria
   ALLOW_PUBLIC_REGISTER=false
   COOKIE_SECURE=auto
   JWT_EXPIRE_MINUTES=480
   ```

   Reglas de `DB_PASS`: mínimo 8 caracteres y al menos tres de estos grupos:
   mayúsculas, minúsculas, números y símbolos. Evita `$`, comillas y barras para
   no complicar Docker Compose. **No uses la contraseña de ejemplo.**

   Genera `JWT_SECRET` con:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

4. Verifica que `.env` no se suba a Git. Ya está en `.gitignore`.

## 3. Levantar SQL Server

La base corre en un contenedor llamado `sqlserver_local`, en el puerto 1433.
La primera vez Docker descarga la imagen de SQL Server 2022 (puede tardar varios
minutos y ocupar varios GB).

```powershell
docker compose up -d --wait sqlserver
```

Comprueba que esté sano:

```powershell
docker compose ps
docker logs --tail 30 sqlserver_local
```

Debe aparecer `healthy` o `running`. Si el puerto 1433 ya está ocupado por otro
SQL Server, detén ese servicio o cambia el puerto en `compose.yaml` y en
`DB_SERVER`.

## 4. Crear el esquema (sin datos de tienda)

Este paso crea la base `Gestion_completa_2`, sus 16 tablas, vistas, índices,
disparadores y procedimientos. **No crea productos, ventas ni empleados.**

```powershell
docker compose run --rm sql-init
```

Si la base ya existe, el comando lo detecta y no la vuelve a crear. Para una
instalación desde cero, el resultado termina con:

```text
Esquema creado. Ahora aplica las migraciones con scripts/migrar.py.
```

## 5. Aplicar las migraciones

Las migraciones preparan las sesiones, la auditoría, las facturas y el registro de movimientos de inventario. Ejecuta este paso antes de abrir la nueva versión. Si aún no tienes el entorno de Python, completa primero el apartado 6.1.

```powershell
.venv\Scripts\python.exe scripts\migrar.py --db Gestion_completa_2 --allow-prod --confirmar Gestion_completa_2
```

Debe mostrar:

```text
UP 0001_auth_seguridad
UP 0002_ventas_integridad
UP 0003_seguridad_operativa
UP 0004_factura_ruta_larga
UP 0005_operaciones
UP 0006_cobros
UP 0007_ordenes_cobro
UP 0008_pagos_mixtos
UP 0009_turnos
UP 0010_carritos
UP 0011_devoluciones
UP 0012_lotes
UP 0013_finanzas
UP 0014_autorizaciones
UP 0015_fidelidad
UP 0016_sucursales
UP 0017_reembolsos
UP 0018_point
UP 0019_cfdi
UP 0020_intentos_caja
```

`--allow-prod` y `--confirmar` son obligatorios porque el nombre no termina en
`_test`. Son una protección para no aplicar cambios por accidente a una base
equivocada.

## 6. Instalar Python, Node y compilar

### 6.1 Entorno de Python

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade "pip>=26.2"
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

### 6.2 Dependencias de la interfaz

```powershell
cd frontend
npm ci
npm run build
cd ..
```

`npm run build` genera `frontend/dist`. La ventana nativa carga esa carpeta; si
no existe, la pantalla puede quedar en blanco.

## 7. Crear el primer DUENO

La base no trae usuarios ni contraseñas. Este paso crea el único dueño inicial,
los estatus `Activo/Inactivo` y el cliente genérico `Público general`. Sigue sin
crear productos ni ventas.

```powershell
.\.venv\Scripts\python.exe scripts\crear_dueno.py
```

El script pide:

1. Usuario (por ejemplo `dueno`).
2. Contraseña, mínimo 10 caracteres (no se muestra al escribir).
3. Confirmación.

No hay contraseña por defecto. Si ya existe un DUENO activo, el script se niega
a crear otro: así se evita duplicar o reemplazar al propietario.

## 8. Abrir la aplicación de escritorio

```powershell
.\.venv\Scripts\python.exe desktop\main.py
```

La aplicación:

1. Comprueba/inicia el contenedor `sqlserver_local`.
2. Levanta la API local en `127.0.0.1`.
3. Abre la ventana nativa **en pantalla completa**.
4. Muestra la pantalla de inicio de sesión.

Entra con el usuario y la contraseña que creaste. Para cerrar la ventana usa
`Alt+F4` (la pantalla completa no muestra la barra de título).

## 9. Primeros datos: de cero a la primera venta

El orden importa porque un producto necesita una categoría.

1. **Categorías** → `Nuevo` → escribe el nombre (por ejemplo `Bebidas`) → guardar.
2. **Productos** → `Nuevo` → nombre, categoría, precio de compra, precio de venta,
   stock, stock mínimo y código de barras si lo tienes.
3. **Empleados** (opcional): crea cajeros o supervisores. El rol DUENO no se
   puede asignar desde la interfaz; solo existe el dueño inicial.
4. **Ventas** → `Nueva venta` → busca el producto por nombre/código → agrega →
   elige método de pago → confirma.

El cliente `Público general` se crea automáticamente para que la primera venta
no falle por falta de cliente. Si borras ese cliente, crea otro con ese nombre
desde **Clientes**.

### Roles incluidos

| Rol | Uso típico | Alcance |
|---|---|---|
| DUENO | Propietario | Todo, incluidos reportes, respaldos y empleados |
| SUPERVISOR | Encargado | Ventas, compras, inventario, reportes y catálogos |
| CAJERO | Caja | Ventas y consulta; sin compras ni ajustes |
| BODEGUERO | Almacén | Productos, stock y compras; sin ventas |
| PROMOTOR | Promociones | Catálogo y promociones, sin caja |

Los permisos se pueden ajustar por empleado desde **Catálogos → Empleados**.

## 10. Uso diario

- **Panel principal**: ventas del día, ticket promedio, stock bajo y agotados.
- **Ventas**: historial, nueva venta, exportación a Excel/CSV.
- **Compras**: registro de entradas y facturas de proveedor.
- **Inventario**: existencias, movimientos (kardex), ajustes y consulta.
- **Corte de caja**: efectivo/tarjeta/transferencia y diferencia contra el sistema.
- **Reportes**: ventas vs compras, utilidad estimada, productos más vendidos.
- **Respaldos BD** permite guardar una copia `.bak`, restaurar y programar copias diarias o semanales. La segunda carpeta es opcional. Si falta la unidad externa, la copia local se conserva y el error queda en el historial.

## 11. Respaldos y restauración

1. Entra como DUENO.
2. Abre **Respaldos BD**.
3. Pulsa **Crear respaldo**. La copia se guarda en la carpeta que muestra la
   pantalla (por defecto `Documentos\RespaldosBD`).
4. Copia esa carpeta a otro disco o a la nube. Un respaldo en el mismo equipo no
   protege contra robo, incendio o fallo del disco.
5. Para restaurar: escribe la ruta del `.bak`, la contraseña del DUENO y pulsa
   **Restaurar**. La restauración reemplaza la base actual.

Haz un respaldo antes de actualizar el programa o la base. Prueba la
restauración en una base de prueba, no directamente en la operación del día.

## 12. Seguridad mínima

- Cambia la contraseña de ejemplo y no la compartas.
- `ALLOW_PUBLIC_REGISTER=false` impide que cualquiera se registre; el registro
  público, si se activa, crea solo cajeros deshabilitados.
- No publiques `.env` ni la carpeta de respaldos en Git.
- Usa una cuenta de Windows con contraseña y bloqueo automático.
- Revisa **Respaldos BD** cada semana.
- Si el equipo se comparte, crea un usuario por empleado; no todos deben usar
  la cuenta del dueño.

## 13. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `docker: command not found` | Docker no instalado o PATH | Instala Docker Desktop y reinicia la terminal |
| `Cannot connect to the Docker daemon` | Docker Desktop apagado | Ábrelo y espera *Engine running* |
| `port is already allocated` | Otro SQL Server usa 1433 | Detén el otro servicio o cambia el puerto |
| `No se encontró el controlador ODBC` | Falta ODBC Driver 18 | Instálalo y reinicia |
| `Faltan migraciones de seguridad` | No se ejecutó el paso 5 | Ejecuta `scripts\migrar.py` con los dos flags |
| `Ya existe un DUENO activo` | Instalación ya inicializada | Inicia sesión; no ejecutes otra vez el script |
| La ventana queda en blanco | No existe `frontend/dist` | `cd frontend; npm run build` |
| `No hay cliente disponible` | Se borró `Público general` | Créalo en **Clientes** |
| Error de contraseña SQL | `DB_PASS` no cumple la política | Usa 8+ caracteres con mayúscula, minúscula, número y símbolo |
| La app no abre | Puerto local ocupado o error de Python | Revisa la consola y `%TEMP%\mini_super_launcher.log` |

Si necesitas reiniciar la base **desde cero** en una instalación nueva:

```powershell
docker compose down -v
```

> `-v` borra el volumen de SQL Server y **todos los datos**. No lo uses en una
> tienda que ya opera sin haber copiado el respaldo.

## 14. Actualizar una instalación existente

1. Haz un respaldo desde la aplicación y copia el `.bak` fuera del equipo.
2. Detén la aplicación.
3. Actualiza el código.
4. Ejecuta:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install "pip>=26.2"
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   cd frontend
   npm ci
   npm run build
   cd ..
   .\.venv\Scripts\python.exe scripts\migrar.py --db Gestion_completa_2 --allow-prod --confirmar Gestion_completa_2
   ```

5. Abre la aplicación y prueba login, una venta de prueba y un reporte.

## 15. Atajos de VS Code

Abre **Terminal → Run Task** y elige una tarea:

| Tarea | Qué hace |
|---|---|
| `01 Levantar SQL Server` | `docker compose up -d --wait sqlserver` |
| `02 Crear esquema` | Crea la base y tablas (solo esquema) |
| `03 Instalar dependencias Python` | Crea `.venv` e instala requisitos |
| `04 Aplicar migraciones` | Aplica `0001`–`0020` |
| `05 Instalar dependencias Frontend` | `npm ci` |
| `06 Crear primer DUENO` | Pide usuario y contraseña |
| `07 Compilar interfaz` | `npm run build` |
| `08 Abrir aplicación` | Abre la ventana nativa fullscreen |
| `09 Servidor de desarrollo` | API con recarga (solo programadores) |
| `10 Apagar SQL Server` | Detiene el contenedor sin borrar datos |

## 16. Lista de verificación

- [ ] Docker Desktop encendido.
- [ ] `.env` creado, con `DB_PASS` y `JWT_SECRET` propios.
- [ ] `docker compose up -d --wait sqlserver` termina sin error.
- [ ] `docker compose run --rm sql-init` crea el esquema.
- [ ] `scripts\migrar.py` muestra las veinte migraciones en una instalación nueva.
- [ ] Con la tienda ya configurada y la caja cerrada, ejecuta `MiniSuper.exe --comprobar`. El proceso aplica las migraciones pendientes, inicia el servicio local y comprueba SQL Server, el esquema, la API y los recursos de la interfaz. Sale con código 0 si las comprobaciones pasan. No genera cobros de prueba.
- [ ] Dependencias de Python y Node instaladas.
- [ ] `frontend/dist` existe.
- [ ] Se creó el dueño con el asistente o con `scripts\crear_dueno.py`.
- [ ] La app abre en pantalla completa y permite iniciar sesión.
- [ ] Se creó una categoría y un producto de prueba.
- [ ] Se hizo una venta de prueba y se consultó el corte.
- [ ] Se creó un respaldo y se copió fuera del equipo.

Con esto la tienda puede empezar a capturar sus propios datos. El sistema no
trae productos ni ventas de ejemplo: ese es el diseño, no un error.
