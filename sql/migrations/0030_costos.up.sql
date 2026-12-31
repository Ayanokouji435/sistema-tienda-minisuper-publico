-- Conserva los costos capturados. Las nuevas entradas se valoran por el subtotal pagado.
ALTER TABLE dbo.producto ALTER COLUMN costo_promedio decimal(28,12) NOT NULL;
ALTER TABLE dbo.costo_venta ALTER COLUMN costo decimal(24,12) NOT NULL;
GO
CREATE VIEW dbo.v_costo_producto AS
SELECT id_producto, COALESCE(NULLIF(costo_promedio,0),precio_compra,0) costo,
       CASE WHEN unidad_medida='granel' THEN 1000 ELSE 1 END divisor
FROM dbo.producto;
GO
IF OBJECT_ID('dbo.trg_alta_compra_minisuper','TR') IS NOT NULL
EXEC(N'ALTER TRIGGER dbo.trg_alta_compra_minisuper ON dbo.detalle_compra
AFTER INSERT AS
BEGIN
    SET NOCOUNT ON;

    UPDATE p SET stock = p.stock + d.cantidad, actualizado_en = SYSDATETIME(),
        costo_promedio = CAST((
            p.stock * actual.costo + d.importe * actual.divisor
        ) AS decimal(37,12)) / (p.stock + d.cantidad)
    FROM dbo.producto p
    JOIN dbo.v_costo_producto actual ON actual.id_producto=p.id_producto
    JOIN (
        SELECT id_producto, SUM(cantidad) AS cantidad, CAST(SUM(subtotal) AS decimal(22,2)) AS importe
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

-- Una devolución sin reposición reduce las ventas pero no revierte el costo.
ALTER VIEW dbo.v_costo_neto AS
SELECT l.fecha, CAST(l.unidades * c.costo / c.divisor AS decimal(35,12)) costo,
       CASE WHEN l.unidades <> 0 AND (c.estimado=1 OR ISNULL(c.costo,0)=0) THEN 1 ELSE 0 END estimado,
       d.id_producto, l.importe
FROM (
    SELECT v.fecha, d.id_detalle, d.cantidad unidades, d.total_linea importe
    FROM dbo.detalle_venta d JOIN dbo.venta v ON v.id_venta=d.id_venta
    UNION ALL
    SELECT r.fecha, s.id_detalle, CASE WHEN s.reponer=1 THEN -s.cantidad ELSE 0 END, -s.importe
    FROM dbo.detalle_devolucion s JOIN dbo.devolucion r ON r.id_devolucion=s.id_devolucion
) l
JOIN dbo.detalle_venta d ON d.id_detalle=l.id_detalle
LEFT JOIN dbo.costo_venta c ON c.id_detalle=l.id_detalle;
GO

-- Repartir el redondeo en orden estable de producto antes de agrupar por categoría o proveedor.
CREATE FUNCTION dbo.costos_periodo(@inicio date, @fin_exclusivo date)
RETURNS TABLE AS RETURN (
    WITH productos AS (
        SELECT id_producto, SUM(importe) ventas, SUM(estimado) estimadas,
               CAST(SUM(ISNULL(costo,0)) AS decimal(35,12)) costo
        FROM dbo.v_costo_neto
        WHERE fecha>=@inicio AND fecha<@fin_exclusivo
        GROUP BY id_producto
    ), acumulados AS (
        SELECT *, CAST(SUM(costo) OVER (ORDER BY id_producto ROWS UNBOUNDED PRECEDING)
                       AS decimal(35,12)) acumulado
        FROM productos
    )
    SELECT id_producto, ventas, estimadas,
           CAST(ROUND(acumulado,2)-ROUND(acumulado-costo,2) AS decimal(26,2)) costo
    FROM acumulados
);
GO
