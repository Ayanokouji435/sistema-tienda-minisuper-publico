IF EXISTS(SELECT 1 FROM dbo.sucursal WHERE id_sucursal>1) OR EXISTS (SELECT 1 FROM dbo.traspaso)
    THROW 50001, 'Hay sucursales registradas. No se puede revertir.', 1;
DROP TABLE dbo.traspaso,dbo.existencia_sucursal,dbo.sucursal;
