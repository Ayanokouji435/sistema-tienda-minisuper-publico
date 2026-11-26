IF OBJECT_ID(N'dbo.trg_detalle_venta_lock', N'TR') IS NOT NULL
    DROP TRIGGER dbo.trg_detalle_venta_lock;
GO

IF OBJECT_ID(N'dbo.trg_detalle_compra_lock', N'TR') IS NOT NULL
    DROP TRIGGER dbo.trg_detalle_compra_lock;
GO
