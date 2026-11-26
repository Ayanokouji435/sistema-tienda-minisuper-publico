IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.auth_auditoria') AND name = N'IX_auth_auditoria_usuario_accion_fecha'
)
BEGIN
    DROP INDEX IX_auth_auditoria_usuario_accion_fecha ON dbo.auth_auditoria;
END;

IF OBJECT_ID(N'dbo.auth_throttle', N'U') IS NOT NULL
BEGIN
    DROP TABLE dbo.auth_throttle;
END;
