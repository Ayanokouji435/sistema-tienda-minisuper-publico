# Migraciones

Formato: `NNNN_nombre.up.sql` y `NNNN_nombre.down.sql`.

- El runner es `scripts/migrar.py`.
- Solo corre contra bases `*_test` por defecto.
- Produccion exige `--allow-prod --confirmar <nombre_bd>`.
- `--dry-run` lista sin aplicar; `--down NNNN` revierte una version.
- Las migraciones pendientes se confirman juntas. Si falla una, el sistema revierte el lote para volver a intentarlo. `GO` separa los lotes SQL de cada archivo.

Ejemplo:

```powershell
.venv\Scripts\python.exe scripts\migrar.py --dry-run
.venv\Scripts\python.exe scripts\migrar.py
.venv\Scripts\python.exe scripts\migrar.py --down 0001
```

### 0005_operaciones

Añade las columnas faltantes para la factura y la unidad de compra. Crea
`sp_registrar_compra` y mantiene el procedimiento anterior. En cada tabla
de detalle instala el trigger de alta solo si no existe otro trigger activo
de inserción aparte del bloqueo de 0002. Si tu esquema tiene triggers
propios, verifica en una base de prueba que actualicen las existencias, los
totales y el kardex una sola vez. No recalcula operaciones históricas. En tiendas sin productos a granel registra que las cantidades nuevas están en gramos.

La reversión retira el procedimiento nuevo y los dos triggers de alta.
Conserva las columnas de factura y unidad para no borrar datos registrados.

### 0030_costos

Conserva doce decimales del costo promedio y del costo registrado al vender.
El trigger de compras de MiniSuper usa el subtotal pagado. Si la instalación
tiene un trigger propio, comprueba su cálculo del costo promedio al actualizar.
Los costos históricos se conservan con la precisión que tenían al registrarse.

Para cada periodo, el costo se acumula en orden de producto y se redondea el
acumulado a centavos. Cada producto recibe la diferencia entre dos acumulados.
Así se conserva el mismo total al agrupar por categoría o proveedor.
La reversión reduce de nuevo la precisión de ambos campos y puede perder decimales.
