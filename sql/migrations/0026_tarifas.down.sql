IF EXISTS (SELECT 1 FROM dbo.tarifa_venta) OR EXISTS (SELECT 1 FROM dbo.carrito_suspendido WHERE cotizacion IS NOT NULL)
    THROW 51005, 'Hay tarifas o cotizaciones registradas.', 1;
ALTER TABLE dbo.carrito_suspendido DROP CONSTRAINT CK_carrito_cotizacion;
ALTER TABLE dbo.carrito_suspendido DROP COLUMN cotizacion;
DROP TABLE dbo.tarifa_venta;
