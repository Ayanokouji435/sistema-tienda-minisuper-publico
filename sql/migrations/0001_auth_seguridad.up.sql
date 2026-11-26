IF COL_LENGTH(N'dbo.empleado', N'password_actualizada_en') IS NULL
BEGIN
    ALTER TABLE dbo.empleado
        ADD password_actualizada_en DATETIME2(7) NULL;
END;

IF OBJECT_ID(N'dbo.auth_auditoria', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.auth_auditoria (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_auth_auditoria PRIMARY KEY,
        usuario NVARCHAR(80) NOT NULL,
        accion NVARCHAR(50) NOT NULL,
        exito BIT NOT NULL,
        ip NVARCHAR(45) NOT NULL,
        detalle NVARCHAR(1000) NULL,
        fecha DATETIME2(7) NOT NULL CONSTRAINT DF_auth_auditoria_fecha DEFAULT SYSUTCDATETIME()
    );
END;
