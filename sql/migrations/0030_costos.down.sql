DROP FUNCTION dbo.costos_periodo;
DROP VIEW dbo.v_costo_producto;
GO
ALTER TABLE dbo.producto ALTER COLUMN costo_promedio decimal(18,2) NOT NULL;
ALTER TABLE dbo.costo_venta ALTER COLUMN costo decimal(16,4) NOT NULL;
GO
ALTER VIEW dbo.v_costo_neto AS
SELECT v.fecha,CAST(d.cantidad*c.costo/c.divisor AS DECIMAL(26,7)) costo,c.estimado
FROM dbo.detalle_venta d JOIN dbo.venta v ON v.id_venta=d.id_venta
JOIN dbo.costo_venta c ON c.id_detalle=d.id_detalle
UNION ALL
SELECT r.fecha,-CAST(s.cantidad*c.costo/c.divisor AS DECIMAL(26,7)),c.estimado
FROM dbo.detalle_devolucion s JOIN dbo.devolucion r ON s.id_devolucion=r.id_devolucion
JOIN dbo.costo_venta c ON c.id_detalle=s.id_detalle
WHERE s.reponer=1;
GO
IF OBJECT_ID('dbo.trg_alta_compra_minisuper','TR') IS NOT NULL
EXEC(N'ALTER TRIGGER dbo.trg_alta_compra_minisuper ON dbo.detalle_compra
AFTER INSERT AS
BEGIN
    SET NOCOUNT ON;

    UPDATE p SET stock = p.stock + d.cantidad, actualizado_en = SYSDATETIME(),
        costo_promedio = ROUND((
            p.stock * COALESCE(NULLIF(p.costo_promedio, 0), p.precio_compra, 0)
            + d.importe * CASE WHEN p.unidad_medida = ''granel'' THEN 1000 ELSE 1 END
        ) / (p.stock + d.cantidad), 2)
    FROM dbo.producto p
    JOIN (
        SELECT id_producto, SUM(cantidad) AS cantidad, SUM(cantidad * costo) AS importe
        FROM inserted GROUP BY id_producto
    ) d ON d.id_producto = p.id_producto;

    UPDATE c SET total = c.total + d.importe
    FROM dbo.compra c
    JOIN (
        SELECT id_compra, SUM(subtotal) AS importe
        FROM inserted GROUP BY id_compra
    ) d ON d.id_compra = c.id_compra;

    INSERT dbo.movimiento_inventario
        (fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, id_empleado)
    SELECT c.fecha, d.id_producto, ''E'', d.cantidad, ''COMPRA'', c.id_compra, c.id_empleado
    FROM inserted d JOIN dbo.compra c ON c.id_compra = d.id_compra;
END;');
GO
