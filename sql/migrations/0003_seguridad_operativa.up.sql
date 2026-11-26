-- Endurecimiento operativo: throttles persistentes, indices y corte de sesiones.
IF OBJECT_ID(N'dbo.auth_throttle', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.auth_throttle (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_auth_throttle PRIMARY KEY,
        clave CHAR(64) NOT NULL,
        tipo VARCHAR(20) NOT NULL,
        fecha DATETIME2(7) NOT NULL CONSTRAINT DF_auth_throttle_fecha DEFAULT SYSUTCDATETIME()
    );
END;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.auth_throttle') AND name = N'IX_auth_throttle_clave_tipo_fecha'
)
BEGIN
    CREATE INDEX IX_auth_throttle_clave_tipo_fecha
        ON dbo.auth_throttle (clave, tipo, fecha);
END;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.auth_auditoria') AND name = N'IX_auth_auditoria_usuario_accion_fecha'
)
BEGIN
    CREATE INDEX IX_auth_auditoria_usuario_accion_fecha
        ON dbo.auth_auditoria (usuario, accion, fecha);
END;

-- Invalida tokens emitidos antes de este despliegue. El login sigue
-- funcionando: solo obliga a renovar la sesion una vez.
UPDATE dbo.empleado
SET password_actualizada_en = SYSUTCDATETIME()
WHERE password_actualizada_en IS NULL;
