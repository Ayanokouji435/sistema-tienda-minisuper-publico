# Migraciones

Formato: `NNNN_nombre.up.sql` y `NNNN_nombre.down.sql`.

- El runner es `scripts/migrar.py`.
- Solo corre contra bases `*_test` por defecto.
- Produccion exige `--allow-prod --confirmar <nombre_bd>`.
- `--dry-run` lista sin aplicar; `--down NNNN` revierte una version.
- Cada archivo se ejecuta en una transaccion; no uses `GO` dentro de bloques que deban ser atomicos.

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
