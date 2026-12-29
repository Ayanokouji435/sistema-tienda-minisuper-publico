-- Un comprobante por venta. Las autorizaciones de terminal pueden repetirse otro día.
IF OBJECT_ID(N'dbo.cobro_electronico', N'U') IS NULL
    CREATE TABLE dbo.cobro_electronico (
        id_venta BIGINT NOT NULL PRIMARY KEY REFERENCES dbo.venta(id_venta),
        canal VARCHAR(20) NOT NULL,
        referencia VARCHAR(64) NOT NULL,
        periodo DATE NOT NULL,
        CONSTRAINT UQ_cobro_referencia UNIQUE (canal, referencia, periodo)
    );
