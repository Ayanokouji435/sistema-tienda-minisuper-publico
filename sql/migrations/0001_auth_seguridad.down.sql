IF OBJECT_ID(N'dbo.auth_auditoria', N'U') IS NOT NULL
    DROP TABLE dbo.auth_auditoria;

IF COL_LENGTH(N'dbo.empleado', N'password_actualizada_en') IS NOT NULL
    ALTER TABLE dbo.empleado DROP COLUMN password_actualizada_en;
