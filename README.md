# Sistema Tienda MiniSuper 1.0.6

Punto de venta para Windows con inventario, compras, caja y reportes. La aplicación abre en pantalla completa y usa SQL Server en Docker.

[Descargar la versión estable para Windows x64](https://github.com/Ayanokouji435/sistema-tienda-minisuper-publico/releases/latest/download/MiniSuper-Instalador.exe) · [Manual en PDF](manual/Manual_Usuario_MiniSuper.pdf) · [Guía de instalación](INSTALACION.md)

## Capturas de pantalla

Las siguientes imágenes muestran una tienda de demostración. Pulsa una captura para ampliarla.

### Novedades de la versión 1.0.6

En la recarga de ejemplo, el cliente recibe $50 de tiempo aire y paga $53.50 en efectivo. La pantalla separa los $3.50 de comisión antes de confirmar el cobro. El proveedor y la operación son simulados.

| Recargas con comisión | Ticket digital con código QR |
| --- | --- |
| [![Catálogo del servidor elegido por el dueño y desglose del cobro](manual/capturas/recargas.png)](manual/capturas/recargas.png) | [![Código QR y opciones para compartir el ticket](manual/capturas/ticket-qr.png)](manual/capturas/ticket-qr.png) |
| **Favoritos del cajero** | **Recepción de compras con lector** |
| [![Accesos a productos favoritos en una venta](manual/capturas/favoritos.png)](manual/capturas/favoritos.png) | [![Unidades recibidas y pendientes de una orden](manual/capturas/recepcion.png)](manual/capturas/recepcion.png) |
| **Caducidades y reposición** | **Conteo físico con apoyo del celular** |
| [![Descuento sugerido para un lote próximo a vencer y existencias por producto](manual/capturas/abasto.png)](manual/capturas/abasto.png) | [![Importación del conteo del celular y revisión de diferencias](manual/capturas/conteo.png)](manual/capturas/conteo.png) |
| **Asistente de la tienda** | **Pronóstico de ventas** |
| [![Consulta de los productos más vendidos del mes](manual/capturas/asistente.png)](manual/capturas/asistente.png) | [![Ventas estimadas para los próximos 30 días](manual/capturas/pronostico.png)](manual/capturas/pronostico.png) |

### Vista general

[![Panel con ventas semanales, métodos de pago e indicadores de inventario](manual/capturas/panel.png)](manual/capturas/panel.png)

| Punto de venta | Inventario |
| --- | --- |
| [![Carrito con artículos y total a cobrar](manual/capturas/carrito.png)](manual/capturas/carrito.png) | [![Inventario y existencias](manual/capturas/inventario.png)](manual/capturas/inventario.png) |
| **Reportes** | **Empleados y permisos** |
| [![Reporte de ventas, compras y utilidad](manual/capturas/reportes.png)](manual/capturas/reportes.png) | [![Empleados por rol](manual/capturas/empleados.png)](manual/capturas/empleados.png) |
| **Inicio de sesión** | **Identidad de la tienda** |
| [![Acceso al sistema](manual/capturas/login.png)](manual/capturas/login.png) | [![Personalización de nombre y logos](manual/capturas/identidad.png)](manual/capturas/identidad.png) |

### Primera instalación

| 1. Personaliza la tienda | 2. Crea al dueño | 3. Agrega empleados |
| --- | --- | --- |
| [![Nombre y logos](manual/capturas/tienda.png)](manual/capturas/tienda.png) | [![Cuenta de administrador principal](manual/capturas/titular.png)](manual/capturas/titular.png) | [![Usuarios con sus roles](manual/capturas/equipo.png)](manual/capturas/equipo.png) |

## Instalar en Windows

1. Descarga [MiniSuper-Instalador.exe](https://github.com/Ayanokouji435/sistema-tienda-minisuper-publico/releases/latest/download/MiniSuper-Instalador.exe) desde GitHub.
2. Abre **MiniSuper-Instalador.exe** y pulsa **Instalar**. Mantén internet conectado y autoriza los cambios que solicite Windows. Si te pide reiniciar, conserva el archivo en su carpeta e inicia sesión con la misma cuenta. El asistente intentará continuar solo. Si no aparece, vuelve a abrir el archivo.
3. En una instalación nueva, indica el nombre de la tienda y crea la cuenta del dueño. Puedes agregar cajeros, bodegueros, supervisores y promotores, cada uno con su propia contraseña. Puedes retomar el asistente al abrir **Sistema Tienda MiniSuper** desde el Escritorio.
4. Pulsa **Guardar y terminar**. Cuando termine la comprobación, pulsa **Finalizar** para abrir la caja. En una actualización se comprueba la tienda existente sin volver a pedir los datos del dueño.

El instalador conserva la carpeta de una instalación anterior. La ruta inicial es
`%LOCALAPPDATA%\Programs\Sistema Tienda MiniSuper`. Cada vez que lo abras, arrancará Docker
Desktop y SQL Server si estaban detenidos. Windows o Docker pueden pedir
autorización durante el primer uso.

Si Docker se reinicia con la aplicación abierta, Sistema Tienda MiniSuper conserva el carrito
y vuelve a conectarse cuando SQL Server esté disponible. Si se interrumpió un
cobro, comprueba el historial de ventas antes de volver a cobrar.

Entra como dueño y abre **Identidad de la tienda** para cambiar el nombre, el
subtítulo y los logos que se muestran en la aplicación, los tickets y los
reportes PDF y Excel. Los logos son opcionales y deben ser PNG o WebP con fondo transparente de hasta 2 MB. Sin logo se muestra solo el nombre y, si lo indicaste, el subtítulo.

## Actualizaciones

Si usas la versión 1.0.2 o una anterior, haz un respaldo, cierra la aplicación e instala la versión nueva en la misma carpeta. El instalador conserva los datos y las cuentas.

Desde la versión 1.0.3, la aplicación de Windows consulta GitHub al abrirse y cada seis horas. Descarga y verifica las actualizaciones en segundo plano. Solo el dueño puede pulsar **Instalar actualización** y confirmar el cierre del programa. Termina los cobros y guarda tu trabajo antes de confirmar. Si no hay conexión, puedes seguir usando la tienda con tu base local.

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
.\.venv\Scripts\python.exe -m pip install "pip>=26.2"
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\migrar.py --db Gestion_completa_2 --allow-prod --confirmar Gestion_completa_2
.\.venv\Scripts\python.exe scripts\crear_dueno.py

cd frontend
npm ci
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
- **Turnos de caja** permite abrir con fondo, registrar entradas, gastos y retiros y comparar el efectivo al cierre.
- **Lotes y reposición** reúne las caducidades, mermas, sugerencias, carga de productos por Excel y etiquetas.
- **Sucursales** permite al dueño repartir mercancía entre sedes y consultar cantidades por lote. La caja y las compras operan en Matriz.
- **Pedidos** usa el folio de la venta suspendida. Muestra el resumen al cliente y permite retomarlo sin reservar existencias. El dueño puede descargar un catálogo PDF en Lotes y reposición.
- **Pantalla del cliente** se abre desde **Nueva venta → Pedido y pantalla del cliente**. En Windows puedes mover la ventana a otro monitor. El total se actualiza mientras agregas artículos y la ventana se cierra al terminar la venta.
- **Tickets** intenta imprimir en la térmica al cobrar. Si no está disponible, se abre la impresión del ticket. Puedes reimprimir desde **Ver e imprimir ticket** sin repetir el cobro.
- **Monedero** registra puntos por cliente. El dueño y los supervisores pueden canjearlos en efectivo. En promociones se admiten grupos completos de 2x1 y 3x2 por pieza.
- **Finanzas** muestra la utilidad estimada y el flujo. El dueño gestiona límites, abonos, pagos a proveedores, conciliaciones y PIN de descuento.
- **Respaldos** permite crear y restaurar archivos `.bak`, programar la tarea diaria o semanal y verificar una segunda copia.

## Recargas de celular con comisión

El dueño abre **Servicios y CFDI → Proveedores → Recargas y servicios**. Elige Alistae o un servidor HTTPS compatible. Configura la comisión fija en pesos por cada recarga aprobada. Con Alistae, especifica los códigos SKU de tiempo aire separados por coma. El resto de sus servicios conserva el precio sin comisión. Con un servidor propio todo el catálogo es de telefonía. La selección sustituye al proveedor anterior. Antes de cambiarla, resuelve los folios pendientes.

1. Abre el turno y carga el catálogo. Selecciona el operador y el importe.
2. Escribe dos veces el celular mexicano de diez dígitos. Revisa el número y el desglose con el cliente antes de confirmar. Una recarga de $50 con comisión de $3.50 requiere $53.50 en efectivo.
3. Si se aprueba, el proveedor recibe la solicitud por $50. La caja registra $53.50 y **Finanzas** suma $3.50 a la utilidad y el flujo. El cálculo supone que el saldo enviado al operador se consume al valor nominal.
4. Ante un rechazo devuelve todo el efectivo. Si el estado es pendiente, consulta el mismo folio. No envíes otra recarga. El dueño puede conciliar con un comprobante del operador si la consulta no resuelve el caso.

### Contrato para el servidor de tiempo aire

Usa la URL base HTTPS sin parámetros y un token Bearer exclusivo. MiniSuper valida el certificado, no sigue redirecciones y espera JSON. Si tu proveedor utiliza otra API, el servidor que configures deberá traducirla. El modo producción puede consumir saldo real.

| Operación | Solicitud | Respuesta de ejemplo |
|---|---|---|
| Catálogo | `GET /getProducts` | `[{"sku":"TEL50","branch":"Operador","description":"Tiempo aire","amount":"50.00"}]` |
| Envío | `POST /doTransaction` con `{"id":"ABC123","sku":"TEL50","reference":"5555555555","amount":"50.00"}` | `{"id":"ABC123","code":"00","product":"TEL50","reference":"5555555555","amount":"50.00","transaction":"T123","auth":"F123"}` |
| Consulta | `POST /query` con `{"id":"ABC123"}` | Devuelve el estado del mismo folio con el formato de envío. |

Cada SKU debe ser único y tener hasta 20 caracteres alfanuméricos, punto, guion o guion bajo. Un importe cero en el catálogo permite capturar el monto. El servidor debe deduplicar por folio y por la cabecera `Idempotency-Key`. La consulta nunca debe crear una transacción. Usa HTTP 200 o 201. Los códigos `20` y `21` con el folio correspondiente indican rechazo definitivo. Una respuesta desconocida o una aprobación con datos distintos deja el folio pendiente.

## Operación de la versión 1.0.6

- En **Nueva venta**, marca la estrella de un artículo para tenerlo a mano. Se guardan los últimos doce favoritos de cada cajero. Para compartir un ticket, abre **Compartir ticket** y elige QR, WhatsApp, correo o copia. Los QR contienen texto y los tickets largos se dividen en partes.
- En **Catálogos → Promociones**, define el horario de Ciudad de México. Ambos minutos están incluidos. Si termina antes de la hora de inicio se aplica a ambos extremos de los días vigentes. En **Paquete**, usa el precio total del grupo y el número de piezas del mismo artículo. Las piezas sobrantes mantienen su precio. La caja aplica la oferta más favorable.
- En **Compras**, selecciona **Recibir con lector** antes de elegir la orden para iniciar en cero. Compara las unidades recibidas con las pendientes. Para granel ajusta el peso en gramos.
- En **Conteo físico**, descarga la hoja HTML al celular y abre el archivo en un navegador que pueda leer códigos mediante BarcodeDetector. Si no es compatible, escribe los códigos. Las fotos se procesan en el dispositivo. Importa el JSON en un conteo vacío y revisa unidades y cantidades antes de finalizar.
- En **Lotes y reposición**, el dueño ve sugerencias de descuento para lotes que vencen dentro de siete días. Ningún precio cambia automáticamente. La compra recomendada considera las cuatro semanas previas, la misma temporada hace 52 semanas cuando hay ventas netas positivas, los niveles mínimo y máximo, el stock vigente y las órdenes abiertas. El proveedor sugerido se basa en el último costo registrado por proveedor. Confirma el precio antes de comprar.
- **Precios y rotación** identifica artículos sin ventas durante 30, 60 o 90 días. **Reportes** separa la utilidad bruta y el resultado después de mermas, y permite consultar pronósticos de 7 o 30 días. Son estimaciones que pueden cambiar con la demanda.
- El **Asistente de la tienda** consulta indicadores locales mediante preguntas sobre ventas, gastos, utilidad, horarios, productos, caducidades y reposición. Reconoce hoy, ayer, semana y mes en curso, y periodos de 7 o 30 días. Muestra el periodo interpretado. No envía preguntas a terceros.

## Red de sucursales independientes

El servidor opcional de la red se ejecuta por separado en un equipo administrado por el dueño. Cada tienda mantiene su catálogo y su inventario. La sincronización comparte una copia de los nombres, códigos, unidades, existencias de Matriz y ventas netas del día. No crea ventas ni traspasos entre bases.

1. En un servidor con el código y las dependencias de Python, define `MINISUPER_SUCURSALES` como un objeto JSON que asigne a cada nombre de tienda un token aleatorio exclusivo de al menos 32 caracteres ASCII sin espacios. Define `MINISUPER_ARCHIVO_RED` con la ruta privada y persistente de una base SQLite de esa cadena.
2. Inicia `python -m uvicorn scripts.servidor_sucursales:app --host 127.0.0.1 --port 8765` detrás de un proxy HTTPS con certificado válido. Dirige solo `POST /sincronizar` a este servicio. Mantén privados el puerto de caja, SQL Server, los tokens y el archivo SQLite.
3. En **Sucursales → Red de tiendas independientes**, introduce la URL base y el token asignado a esa caja. Autoriza el intercambio. Cada tienda debe conectar con su propio token. Los datos se actualizan cada cinco minutos mientras la aplicación esté abierta o al pulsar **Sincronizar ahora**. Comprueba la fecha de cada tienda, especialmente si hubo una interrupción.
4. Para retirar una tienda, desconéctala en su caja y elimina su clave de la configuración del servidor. La siguiente sincronización de las demás tiendas la excluirá. El administrador conserva la última copia en SQLite hasta que la elimine.

## Cómo conciliar reportes, caja y finanzas

- **Ventas netas**: ventas originales del periodo, incluido el crédito, menos devoluciones y cancelaciones registradas en esas fechas. El historial muestra el importe original y el reembolso acumulado de cada venta. Para conciliar por fecha, usa la hoja **Devoluciones**. Si hoy se devuelve una venta de ayer, el neto de hoy puede ser negativo.
- **Cobros netos**: excluyen las ventas a crédito. Un pago mixto se reparte entre efectivo y el método electrónico. El corte compara únicamente el efectivo de las ventas menos las devoluciones en efectivo. En el resumen del historial de cortes se toma el último conteo de cada día.
- **Utilidad bruta estimada**: ventas netas menos costo de ventas. En **Finanzas**, la utilidad antes de impuestos descuenta además gastos, mermas y comisiones. Las compras de mercancía se reflejan en el costo a medida que se vende.
- **Inventario**: las existencias son actuales. El stock bajo comprende existencias positivas hasta el mínimo del producto, o hasta cinco unidades si no hay un mínimo positivo. Los agotados se cuentan aparte en el panel. Para granel, 1,501 gramos se exportan como 1.501 kg; las cantidades de piezas y kilos no se suman entre sí.
- **Comparación**: se usan los mismos días de duración inmediatamente anteriores. Con una base de cero no se muestra porcentaje. Si la base es negativa, se divide el cambio entre su valor absoluto.

## Factura electrónica de una venta

El dueño abre **Ventas**, elige una venta del historial y despliega **Factura electrónica · CFDI 4.0**. Revisa artículos, descuentos, importe y forma de cobro. Puede usar el timbrado configurado con Facturama o vincular un XML emitido por el [servicio gratuito del SAT](https://wwwmat.sat.gob.mx/aplicacion/75169/servicio-de-facturacion-cfdi-version-4.0-) u otro proveedor. Para crédito o pagos mixtos se requiere el XML externo.

1. Selecciona el XML original de ingreso en MXN de una sola venta cerrada, de hasta 2 MB. Pulsa **Revisar XML**.
2. Compara el emisor, el receptor y los productos. MiniSuper comprueba la estructura, los importes y las cantidades por partida. Usa un concepto por partida, en piezas (H87 o EA), gramos (GRM) o kilogramos (KGM). [Verifica la vigencia en el SAT](https://verificacfdi.facturaelectronica.sat.gob.mx/default.aspx).
3. Marca la confirmación y pulsa **Vincular XML**. Puedes descargar el original desde la venta. El archivo se guarda en la base de datos y se incluye en sus respaldos. Protege las copias porque contienen datos fiscales.
4. Si elegiste una venta equivocada, pulsa **Corregir vínculo** e indica el motivo. El XML queda en el historial. Desvincular, cancelar una venta o devolver artículos en caja no modifica el CFDI en el SAT.

## Recuperar una venta si se corta la conexión

Al confirmar una venta, la caja identifica el intento. Si se pierde la respuesta,
consulta si la operación quedó registrada. Si aparece el folio, comprueba el total
y el cambio. Si aparece una orden pendiente, usa **Retomar cobro**. Si tampoco
puedes consultar el resultado, revisa el historial y las órdenes al recuperar
la conexión antes de abrir una venta nueva.

Si retomaste una venta suspendida y el cobro electrónico vence o se rechaza
sin cargo, vuelve a **Mis ventas suspendidas**. El carrito conserva su folio,
cliente y últimas cantidades. Verifica precios, promociones y existencias antes de cobrar.

## Activar cobros en el escritorio

Entra como dueño en **Catálogos y sistema → Métodos de pago**. El efectivo
siempre está disponible. Elige la confirmación de tarjeta y de transferencia
por separado y guarda los cambios. Las cajas los cargan al abrir una venta.

### Confirmación automática

| Método | Proveedor | Credenciales de producción |
|---|---|---|
| Tarjeta | [Clip Checkout Redireccionado](https://developer.clip.mx/guides/checkout-redireccionado) | API Key y API Secret |
| Tarjeta o SPEI | [Mercado Pago Checkout Pro](https://www.mercadopago.com.mx/developers/es/reference/online-payments/checkout-pro-orders/overview) | Access Token |
| Tarjeta en terminal | [Mercado Pago Point](https://www.mercadopago.com.mx/developers/es/docs/mp-point/payment-processing) | Access Token e ID de terminal en modo PDV |

El proveedor debe habilitar el método en la cuenta del negocio. En **Ventas →
Nueva venta**, revisa el total y pulsa **Generar QR de pago**. El cliente
completa el pago en la página del proveedor. Para SPEI debe usar las instrucciones
de ese cobro. Una transferencia directa a tu CLABE requiere verificación manual.

La caja consulta la orden abierta cada cinco segundos y registra la venta al
recibir la aprobación por el importe exacto. Al cerrar el QR, el servidor sigue
consultando las órdenes en segundo plano mientras esté encendido y las recupera
al reiniciar. Revisa los últimos cobros finalizados y **Ventas → Cobros
pendientes → Retomar cobro**. No generes otro enlace si el cliente ya pagó.
Cada cobro automático pendiente aparta las unidades del carrito. La cantidad
disponible en caja excluye las unidades apartadas y los lotes vencidos. El
inventario físico se descuenta solo al confirmar la venta. Si la orden vence
sin pago, las unidades vuelven a estar disponibles. Las ventas suspendidas
sin cobro no apartan mercancía. Si un lote caduca mientras el cliente paga,
repón la mercancía y vuelve a consultar la misma orden. Antes de cambiar de
cuenta del proveedor, termina los cobros pendientes.

Tras guardar los datos, **Comprobar Mercado Pago** consulta los métodos activos.
**Comprobar Clip** lee las claves locales y, cuando ya existe un QR de Clip,
consulta la última solicitud. Estos botones no generan cargos. En Mercado Pago
la caja espera 24 horas antes de cerrar una orden sin intentos o con intentos
exclusivamente rechazados o cancelados. Si hay un pago en proceso, mantiene la
verificación. Una respuesta parcial requiere revisión.

### Cobrar en Mercado Pago Point

En **Métodos de pago** elige **Automática → Mercado Pago · Terminal Point**.
Escribe el identificador completo de producción que muestra Mercado Pago,
con el formato `MODELO__SERIE`. Guarda el Access Token de la cuenta y pulsa
**Comprobar Mercado Pago**. La caja comprueba que la terminal figura en la cuenta
y está en modo PDV. La configuración del dispositivo se hace en
[Mercado Pago](https://www.mercadopago.com.mx/developers/es/docs/mp-point/configure-terminal).

En **Nueva venta** selecciona **Tarjeta** y pulsa **Enviar a terminal Point**.
Confirma el importe en el dispositivo y espera el folio de venta. Si se perdió
la respuesta, retoma el cobro. Cuando falte el ID de la orden, busca en Mercado
Pago la referencia que indica la caja y usa **Verificar orden de terminal**.
Si Mercado Pago confirma que nunca creó la orden y que no existe cargo, el
dueño puede cerrar el intento sin ID con su contraseña y el folio de aclaración
pasados 30 minutos. No repitas el cobro si el estado sigue en duda.

Si Point informa que ya hay otra orden en espera, resuelve esa operación en
la terminal antes de continuar. El intento rechazado libera la mercancía.

### Reembolsar una venta

En **Ventas** abre el detalle como dueño y elige **Devolver artículos** o
**Cancelar venta**. Comprueba las cantidades y qué mercancía puedes reponer.
Si ya devolviste el dinero por fuera, elige el registro manual e indica el folio.
Para cobros por QR o Point verificados, puedes elegir **Solicitar desde la caja** si el
pago es elegible en [Mercado Pago](https://www.mercadopago.com.mx/developers/es/docs/sales-processing/cancellations-and-refunds)
o [Clip](https://developer.clip.mx/guides/reembolsos). Revisa el importe y confirma
con la contraseña del dueño. En pagos mixtos se devuelve primero el efectivo.

Si falta la respuesta, abre **Ventas → Reembolsos por verificar**. El botón
**Verificar reembolso** consulta al proveedor sin enviar otro reembolso.
Si se perdió el ID, búscalo en la cuenta del proveedor. Mientras la solicitud
siga pendiente se reserva el efectivo del turno y se bloquean otras devoluciones
de esa venta. Si el proveedor confirma que la operación no se realizó, recupera
el efectivo entregado y conserva el folio de aclaración. El dueño puede registrar
esa aclaración transcurridos 30 minutos. El tiempo por sí solo no anula el intento.

Las credenciales se guardan cifradas en la base. La clave local se guarda en
el perfil de Windows que ejecuta la API. Si cambias de equipo o perfil,
vuelve a introducir las credenciales. Déjalas vacías para conservarlas.
La caja verifica el acceso al generar el cobro. Prueba cada método con tu
cuenta antes de usarlo con clientes.

### Confirmación manual

- **Tarjeta**. Selecciona una terminal externa e indica su nombre. Si no
  tienes terminal, selecciona Clip o Mercado Pago y pega el enlace HTTPS
  reutilizable de monto abierto de tu negocio. Comprueba el QR y el destinatario.
  El QR abre el enlace del proveedor y el cliente introduce el importe.
- **Transferencia SPEI**. Elige la modalidad manual y captura banco, titular y CLABE
  de 18 dígitos. Revisa el destinatario antes de compartirlo.

Guarda los cambios y abre **Ventas → Nueva venta**. Antes de confirmar,
verifica la aprobación en la terminal o el abono en la cuenta del negocio
por el importe exacto. Captura el folio de operación o la clave de rastreo.
El sistema registra el método y la referencia. La confirmación es manual.
Nunca captures el número de tarjeta, NIP, CVV ni contraseñas.
Si ya se realizó el pago y ocurre un error, consulta primero el historial
y al proveedor para evitar cobrar dos veces.

## Estructura

```text
backend/            API FastAPI, autenticación y lógica compartida de la tienda
frontend/           React + Vite; frontend/dist es lo que carga el escritorio
desktop/main.py     Lanzador pywebview y respaldos programados
desktop/impresion.py Selección de impresoras y coordinación de los envíos
desktop/qt/         Adaptador PyQt5 para impresión térmica sin ventanas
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
y compras. `historial.py`, `reportes.py`, `tickets.py` y
`respaldos.py` agrupan las operaciones de consulta, impresión y mantenimiento.

Para actualizar desde el código fuente, aplica las migraciones antes de abrir
la tienda. La versión `0005` incorpora el registro de compras con factura y
la actualización de totales, existencias y movimientos en el esquema público.
La `0006` crea el registro de comprobantes electrónicos y la `0007` añade
las órdenes de pago. Las versiones `0008` a `0018` incorporan los pagos mixtos,
turnos, ventas suspendidas, devoluciones, lotes, finanzas, autorizaciones,
monedero, sucursales, solicitudes de reembolso y órdenes Point.
La versión `0019` añade el archivo local de XML de ventas.
La versión `0020` relaciona cada intento de caja con su venta u orden electrónica.
El ejecutable instalado aplica las migraciones pendientes antes de abrir la caja.
Haz una copia de la base antes de actualizar.
Si tenías una tarea semanal que apuntaba al archivo anterior, vuelve a crearla
desde **Respaldos** para que apunte a `desktop/main.py --backup-auto`.

La única interfaz de la tienda se inicia con `python desktop/main.py`.
Con el frontend compilado, `python desktop/main.py --comprobar` verifica SQL Server,
el esquema, la API y los recursos de la interfaz sin abrir la ventana.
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
