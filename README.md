# Sistema Tienda MiniSuper 1.0.2

Punto de venta, compras, inventario, caja, reportes y respaldos para una tienda
pequeña. Backend **FastAPI + SQL Server**; interfaz **React 18 + TypeScript +
Vite 6**; escritorio nativo con **pywebview/WebView2**, sin navegador.

La aplicación abre siempre en **pantalla completa**.

## Instalar en Windows

1. Descarga [MiniSuper-Instalador.exe](https://github.com/Ayanokouji435/sistema-tienda-minisuper-publico/releases/latest/download/MiniSuper-Instalador.exe) desde GitHub.
2. Ejecuta el instalador, elige la carpeta y sigue el progreso. Si falta una dependencia, el asistente la instala y te avisa si Windows pide un reinicio.
3. En una instalación nueva, configura el nombre y los logos de la tienda y crea la cuenta del dueño. Puedes retomar el asistente al abrir **Mini Super** desde el Escritorio.
4. Para anclarlo, busca **Mini Super** en Inicio y elige **Anclar a la barra de tareas**.

El programa queda en `<carpeta elegida>\MiniSuper.exe`. Por defecto se instala en
`%LOCALAPPDATA%\Programs\Mini Super`. Cada vez que lo abras, arrancará Docker
Desktop y SQL Server si estaban detenidos. Windows o Docker pueden pedir
autorización durante el primer uso.

Si Docker se reinicia con la aplicación abierta, Mini Super conserva el carrito
y vuelve a conectarse cuando SQL Server esté disponible. Si se interrumpió un
cobro, comprueba el historial de ventas antes de volver a cobrar.

Entra como dueño y abre **Identidad de la tienda** para cambiar el nombre, el
subtítulo y los logos que se muestran en la aplicación, los tickets y los
reportes PDF. Los ajustes se conservan al cerrar y volver a abrir.

## Distribución sin datos

La base que se entrega es **solo esquema**. No incluye productos, ventas,
compras, clientes, proveedores ni empleados de ejemplo. Quien descarga el
programa da de alta su propio catálogo.

El asistente de Windows crea la primera cuenta de dueño. Si ejecutas el sistema
desde el código fuente, usa `scripts/crear_dueno.py` para crearla. No hay usuario
ni contraseña por defecto.

## Ejecutar desde el código fuente

Requisitos: Windows 10/11, Docker Desktop, Python 3.11+, Node.js 20+,
Microsoft ODBC Driver 18 y WebView2.

```powershell
Copy-Item .env.example .env
# Edita .env: DB_PASS, JWT_SECRET y DB_NAME=Gestion_completa_2

docker compose up -d --wait sqlserver
docker compose run --rm sql-init

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\migrar.py --db Gestion_completa_2 --allow-prod --confirmar Gestion_completa_2
.\.venv\Scripts\python.exe scripts\crear_dueno.py

cd frontend
npm install
npm run build
cd ..

.\.venv\Scripts\python.exe desktop\main.py
```

La guía detallada, con capturas y solución de problemas, está en
[`INSTALACION.md`](INSTALACION.md) y en
[`manual/Manual_Usuario_MiniSuper.pdf`](manual/Manual_Usuario_MiniSuper.pdf).

## Qué hace

- **Ventas**: búsqueda por nombre/código, carrito, métodos de pago, ticket.
- **Compras**: entradas de mercancía, proveedores y facturas.
- **Inventario**: existencias, kardex, ajustes y alertas de stock.
- **Caja**: corte por efectivo, tarjeta y transferencia.
- **Reportes**: ventas, compras, utilidad y productos más vendidos.
- **Catálogos**: productos, categorías, promociones, empleados, clientes.
- **Respaldos**: copia `.bak`, restauración y tarea semanal.

## Estructura

```text
backend/            API FastAPI, autenticación y lógica compartida de la tienda
frontend/           React + Vite; frontend/dist es lo que carga el escritorio
desktop/main.py     Lanzador pywebview y respaldos programados
desktop/qt/         Interfaz clásica PyQt5 e impresión térmica
sql/233.sql         Esquema base (sin INSERT de datos comerciales)
sql/migrations/     Migraciones versionadas up/down
scripts/            Migraciones y creación del primer DUENO
compose.yaml        SQL Server 2022 + creación idempotente del esquema
.vscode/            Tareas paso a paso para VS Code
manual/             Guía PDF y capturas de la aplicación
tests/              Pruebas de regresión
```

Dentro de `backend/`, los routers validan las solicitudes y los permisos.
`db.py` gestiona conexiones y transacciones. `operaciones.py` guarda las ventas
y compras de ambas interfaces. `historial.py`, `reportes.py`, `tickets.py` y
`respaldos.py` agrupan las operaciones de consulta, impresión y mantenimiento.

Para actualizar desde el código fuente, aplica las migraciones antes de abrir
la tienda. La versión `0005` incorpora el registro de compras con factura y
la actualización de totales, existencias y movimientos en el esquema público.
Si tenías una tarea semanal que apuntaba al archivo anterior, vuelve a crearla
desde **Respaldos** para que apunte a `desktop/main.py --backup-auto`.

La interfaz clásica se inicia con `python -m desktop.qt` desde la raíz.
Ejecuta `python -m unittest discover -s tests` para comprobar la lógica local.
La prueba de integración se habilita cuando `DB_NAME` termina en `_test`.
Requiere el esquema migrado, el dueño y el cliente inicial. Revierte sus
operaciones al terminar, aunque los contadores de identidad pueden avanzar.

## Seguridad

- Sesión con cookie HttpOnly + SameSite=Strict; `COOKIE_SECURE=auto`.
- Contraseñas con bcrypt; nunca se guardan en texto plano.
- Registro público apagado por defecto (`ALLOW_PUBLIC_REGISTER=false`).
- Límite de intentos de login y bitácora de autenticación.
- El dueño puede delegar la gestión de empleados. El encargado solo puede
  administrar cuentas con permisos que él mismo posee. No puede modificar
  su propia cuenta, la del dueño ni la de otro encargado, ni delegar esa función.
- El permiso de exportar reportes exige acceso a la sección correspondiente.
  El reporte general, el corte de caja y los movimientos de inventario
  están reservados al dueño.
- Para cambiar la contraseña del dueño, selecciona su cuenta en **Catálogos →
  Empleados → Editar** y confirma la contraseña actual. Los cambios de acceso
  y la restauración de una base requieren volver a iniciar sesión.
- Respaldos opcionalmente cifrados con `BACKUP_ENCRYPTION_CERT`.
- `.env`, `.venv`, `node_modules` y los respaldos no se versionan.

Antes de actualizar una tienda que ya opera: respaldo verificado y migraciones
probadas primero en una base `_test`.

## Licencia

Uso interno. No se incluyen credenciales, bases de datos, respaldos ni datos de
terceros.
