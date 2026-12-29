IF EXISTS(
    SELECT 1 FROM dbo.intento_caja i LEFT JOIN dbo.orden_cobro o ON o.orden=i.orden
    WHERE o.intento_point IS NULL OR i.carrito IS NOT NULL OR i.intento<>o.intento_point
)
    THROW 50001, 'Hay intentos de caja nuevos. No se puede revertir.', 1;
DROP TABLE dbo.intento_caja;
