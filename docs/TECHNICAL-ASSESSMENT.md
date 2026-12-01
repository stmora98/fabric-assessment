# Nivel 2: Evaluación técnica incluida

El assessment portable ejecuta por defecto el **Nivel 1**: postura e
inventario del tenant (capacidad, workspaces, seguridad administrativa,
gobierno y conectividad declarada). Este documento describe el **Nivel 2**,
una pasada incluida y más pesada que evalúa la salud técnica de refrescos de
datasets y dataflows, pensada para ejecutarse en una ventana de bajo tráfico.

## Qué agrega el Nivel 2

Usando el endpoint tenant-wide `admin/capacities/refreshables`, el Nivel 2
lee, **por cada dataset y dataflow visible al administrador**:

- Número total de refrescos y de fallos.
- Duración promedio y tamaño aproximado.
- Días desde el último refresco exitoso.

Con esa información genera hallazgos de:

- **Alta tasa de fallos de refresco** (crítico).
- **Refrescos lentos o críticamente lentos** (warning/crítico).
- **Datasets/dataflows sin refresco reciente** (warning).
- **Elementos de gran tamaño**, candidatos a revisión de modelado (info).
- **Resumen agregado** de refrescos del tenant (info).

Es información **agregada y estadística**: nunca descarga el contenido de un
dataset, una tabla o un reporte.

## Cómo habilitarlo

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<TENANT_ID>" `
  -ClientId "<CLIENT_ID>"
```

El mismo comando ejecuta ambos niveles en una sola corrida: no hace falta un
script separado, un switch adicional ni una segunda autenticación.

## Por qué ejecutarlo en horario no crítico

El Nivel 2 consulta el detalle de refresco de **todos** los datasets y
dataflows del tenant, lo que implica más llamadas a las APIs administrativas
que el Nivel 1. Aunque son operaciones de solo lectura, en tenants grandes
puede representar una carga adicional perceptible sobre las APIs
administrativas de Fabric/Power BI.

Recomendaciones:

- Ejecutarlo fuera del horario laboral pico del cliente, o durante una
  ventana de mantenimiento ya acordada.
- Usar el parámetro de *pacing* para espaciar las llamadas:

  ```powershell
  .\scripts\run-assessment.ps1 `
    -TenantId "<TENANT_ID>" `
    -ClientId "<CLIENT_ID>" `
    -PacingMs 500
  ```

  El runner aplica un pacing por defecto de 250 ms entre llamadas. Usa
  `-PacingMs 0` solo si ya
  confirmaste con el cliente que la ventana es de bajo tráfico y no se
  requiere espaciamiento adicional.
- Si el tenant es muy grande, considera dividir la ejecución usando
  `-Resume` y el checkpoint incorporado, retomando la recolección en otra
  ventana si es necesario.

## Permisos

El Nivel 2 de refreshables **no requiere permisos adicionales** a los ya documentados en
[`PERMISSIONS.md`](PERMISSIONS.md). El endpoint `admin/capacities/refreshables`
usa los mismos scopes `Tenant.Read.All` / `Capacity.Read.All` (delegados) o
`Tenant.Read.All` (aplicación) ya aprobados para el Nivel 1.

## Qué no cubre todavía el Nivel 2

- Calidad de datos (duplicados, completitud, consistencia de negocio).
- Rendimiento de consultas DAX o de reportes.
- Detalle de errores específicos de cada refresco (solo cuenta fallos).
- Notebooks, Spark jobs y ejecuciones de pipelines fuera de refrescos de
  dataset/dataflow.
- Costos y FinOps.

Estos puntos siguen correspondiendo a una evaluación de **Nivel 3**,
presencial y consultiva.
