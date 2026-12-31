CREATE TABLE dbo.meta_venta (
    mes DATE PRIMARY KEY CHECK (DAY(mes)=1),
    importe DECIMAL(14,2) NOT NULL CHECK (importe>=0)
);
CREATE TABLE dbo.reporte_periodico (
    frecuencia VARCHAR(10) PRIMARY KEY CHECK(frecuencia IN ('DIARIO','SEMANAL','MENSUAL')),
    activo BIT NOT NULL DEFAULT 0,
    inicio DATE NULL,
    fin DATE NULL,
    generado DATETIME2 NULL,
    pdf VARBINARY(MAX) NULL
);
INSERT dbo.reporte_periodico(frecuencia) VALUES ('DIARIO'),('SEMANAL'),('MENSUAL');
