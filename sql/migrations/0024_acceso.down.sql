IF EXISTS (SELECT 1 FROM dbo.pin_acceso) OR EXISTS (SELECT 1 FROM dbo.perfil_acceso)
   OR EXISTS (SELECT 1 FROM dbo.sesion_bloqueada WHERE caduca>SYSUTCDATETIME())
    THROW 51003, 'Hay perfiles, PIN o sesiones bloqueadas. No se puede revertir.', 1;
DROP TABLE dbo.perfil_empleado;
DROP TABLE dbo.perfil_acceso;
DROP TABLE dbo.sesion_bloqueada;
DROP TABLE dbo.pin_acceso;
