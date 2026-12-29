-- Un formulario de venta puede producir una venta directa o una orden, nunca ambas.
CREATE TABLE dbo.intento_caja (
    intento UNIQUEIDENTIFIER PRIMARY KEY,
    empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    id_venta BIGINT NULL REFERENCES dbo.venta(id_venta),
    orden CHAR(32) NULL REFERENCES dbo.orden_cobro(orden),
    carrito UNIQUEIDENTIFIER NULL REFERENCES dbo.carrito_suspendido(id),
    CONSTRAINT CK_intento_destino CHECK(
        (id_venta IS NULL AND orden IS NOT NULL) OR (id_venta IS NOT NULL AND orden IS NULL)
    )
);
CREATE UNIQUE INDEX UX_intento_orden ON dbo.intento_caja(orden) WHERE orden IS NOT NULL;
CREATE UNIQUE INDEX UX_intento_venta ON dbo.intento_caja(id_venta) WHERE id_venta IS NOT NULL;
INSERT dbo.intento_caja(intento,empleado,orden)
SELECT intento_point,empleado,orden FROM dbo.orden_cobro WHERE intento_point IS NOT NULL;
