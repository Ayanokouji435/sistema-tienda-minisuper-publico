ALTER TABLE dbo.promocion DROP CONSTRAINT CK_promocion_tipo;
ALTER TABLE dbo.promocion ADD CONSTRAINT CK_promocion_tipo CHECK(tipo IN ('PORCENTAJE','FIJO','2X1','3X2'));
CREATE TABLE dbo.monedero (
    id_cliente INT PRIMARY KEY REFERENCES dbo.cliente(id_cliente),
    porcentaje DECIMAL(5,2) NOT NULL CHECK(porcentaje BETWEEN 0 AND 100),
    actualizado DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado)
);
CREATE TABLE dbo.puntos (
    id_movimiento BIGINT IDENTITY PRIMARY KEY,
    id_cliente INT NOT NULL REFERENCES dbo.monedero(id_cliente),
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    id_devolucion BIGINT NULL REFERENCES dbo.devolucion(id_devolucion),
    fecha DATETIME2 NOT NULL,
    porcentaje DECIMAL(5,2) NOT NULL,
    ganados BIGINT NOT NULL,
    usados BIGINT NOT NULL,
    UNIQUE (id_venta,id_devolucion)
);
CREATE INDEX IX_puntos_cliente ON dbo.puntos(id_cliente,id_movimiento) INCLUDE(ganados,usados);
ALTER TABLE dbo.costo_venta ADD puntos_usados BIGINT NOT NULL CONSTRAINT DF_costo_puntos DEFAULT 0;
GO
CREATE VIEW dbo.v_monedero AS
SELECT m.id_cliente,m.porcentaje,COALESCE(SUM(p.ganados-p.usados),0) saldo
FROM dbo.monedero m LEFT JOIN dbo.puntos p ON p.id_cliente=m.id_cliente
GROUP BY m.id_cliente,m.porcentaje;
