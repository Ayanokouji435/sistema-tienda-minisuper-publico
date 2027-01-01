CREATE TABLE dbo.red_sucursales (
    id TINYINT NOT NULL PRIMARY KEY DEFAULT 1 CHECK (id=1),
    actualizado DATETIME2 NOT NULL,
    datos NVARCHAR(MAX) NOT NULL CHECK (ISJSON(datos)=1)
);
