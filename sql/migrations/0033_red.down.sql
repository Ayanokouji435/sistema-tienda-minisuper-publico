IF EXISTS (SELECT 1 FROM dbo.red_sucursales)
    THROW 51000, 'Desconecta la red de sucursales antes de revertir.', 1;
DROP TABLE dbo.red_sucursales;
