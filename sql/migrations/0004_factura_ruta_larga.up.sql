-- 0004: la ruta absoluta del PDF de compra se guarda en numero_factura y
-- puede superar los 100 caracteres del esquema original.
IF COL_LENGTH(N'dbo.compra', N'numero_factura') < 1000
BEGIN
    ALTER TABLE dbo.compra ALTER COLUMN numero_factura NVARCHAR(500) NULL;
END;
