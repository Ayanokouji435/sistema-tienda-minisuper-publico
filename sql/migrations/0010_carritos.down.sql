IF EXISTS (SELECT 1 FROM dbo.carrito_suspendido)
    THROW 51002, 'Hay carritos registrados. Se protege el historial.', 1;
GO
DROP TABLE dbo.carrito_suspendido;
