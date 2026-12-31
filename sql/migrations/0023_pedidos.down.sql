IF EXISTS (SELECT 1 FROM dbo.pedido_compra) OR EXISTS (SELECT 1 FROM dbo.factura_compra)
    THROW 51002, 'Hay órdenes o facturas de compra registradas. No se pueden eliminar.', 1;
DROP TABLE dbo.factura_compra;
DROP TABLE dbo.recepcion_pedido;
DROP TABLE dbo.partida_pedido;
DROP TABLE dbo.pedido_compra;
