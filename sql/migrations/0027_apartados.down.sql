IF EXISTS (SELECT 1 FROM dbo.apartado) OR EXISTS (SELECT 1 FROM dbo.envase)
    THROW 51006, 'Hay apartados o envases registrados.', 1;
DROP TABLE dbo.retorno_envase;
DROP TABLE dbo.envase;
DROP TABLE dbo.abono_apartado;
DROP TABLE dbo.apartado;
