IF EXISTS (SELECT 1 FROM dbo.lote_producto) OR EXISTS (SELECT 1 FROM dbo.inventario_ajuste WHERE costo_perdida IS NOT NULL)
    THROW 51004, 'Hay movimientos de lotes o pérdidas registradas.', 1;
GO
ALTER TABLE dbo.inventario_ajuste DROP COLUMN costo_perdida;
DROP TABLE dbo.movimiento_lote;
DROP TABLE dbo.lote_producto;
