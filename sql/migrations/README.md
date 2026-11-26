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
