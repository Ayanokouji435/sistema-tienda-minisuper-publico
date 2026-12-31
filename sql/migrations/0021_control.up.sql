ALTER TABLE dbo.turno_caja ADD
    ciego BIT NOT NULL CONSTRAINT DF_turno_ciego DEFAULT 0,
    arqueo NVARCHAR(1000) NULL CONSTRAINT CK_turno_arqueo CHECK (ISJSON(arqueo)=1);

CREATE TABLE dbo.asistencia (
    id_asistencia BIGINT IDENTITY PRIMARY KEY,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    entrada DATETIME2 NOT NULL,
    salida DATETIME2 NULL,
    CHECK (salida >= entrada)
);
CREATE UNIQUE INDEX UX_asistencia_abierta ON dbo.asistencia(id_empleado) WHERE salida IS NULL;
CREATE INDEX IX_asistencia_entrada ON dbo.asistencia(entrada,id_empleado) INCLUDE(salida);
