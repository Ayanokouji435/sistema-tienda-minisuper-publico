IF EXISTS (SELECT 1 FROM dbo.tienda_local)
    THROW 51007, 'Hay tiendas independientes registradas.', 1;
DROP TABLE dbo.tienda_local;
