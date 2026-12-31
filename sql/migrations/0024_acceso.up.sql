CREATE TABLE dbo.pin_acceso (
    id_empleado INT PRIMARY KEY REFERENCES dbo.empleado(id_empleado),
    hash_pin VARCHAR(100) NOT NULL,
    actualizado DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
CREATE TABLE dbo.sesion_bloqueada (
    huella CHAR(64) PRIMARY KEY,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    caduca DATETIME2 NOT NULL,
    fallos INT NOT NULL DEFAULT 0
);
CREATE INDEX IX_sesion_caduca ON dbo.sesion_bloqueada(caduca);
CREATE TABLE dbo.perfil_acceso (
    id_perfil INT IDENTITY PRIMARY KEY,
    nombre NVARCHAR(60) UNIQUE NOT NULL,
    permisos NVARCHAR(1000) NOT NULL CHECK (ISJSON(permisos)=1)
);
CREATE TABLE dbo.perfil_empleado (
    id_empleado INT PRIMARY KEY REFERENCES dbo.empleado(id_empleado),
    id_perfil INT NOT NULL REFERENCES dbo.perfil_acceso(id_perfil)
);
