# Métricas y eventos de capacidad

Cuando no se proporciona un archivo de eventos, el assessment descubre
automáticamente las KQL Databases de Eventhouse visibles para el usuario y
consulta los eventos oficiales de capacidad de los últimos 7 días. Si no
encuentra una fuente compatible o la consulta falla, conserva el diagnóstico e
intenta como fallback el semantic model activo de **Microsoft Fabric Capacity
Metrics**.

El fallback de Capacity Metrics es **experimental**. Microsoft documenta que el semantic model
solo está soportado para los informes incluidos con la aplicación y que su
consumo externo no está soportado. Por eso:

- Los resultados directos se etiquetan como experimentales.
- No afectan el Health Score.
- Un cambio de esquema o un error de permisos no interrumpe el assessment.
- La consulta directa entrega un snapshot de utilización de las últimas 24 horas,
  no una tendencia histórica soportada.
- Capacity Events continúa siendo la fuente soportada para CU%, throttling,
  recuperación y automatización estable.

La consulta directa requiere que el usuario tenga acceso al workspace, permiso
Read + Build sobre el semantic model y que el tenant setting **Dataset Execute
Queries REST API** esté habilitado. Si no se cumplen, el reporte conserva el
detalle técnico y continúa sin métricas.

## Prioridad de fuentes

1. Si se proporciona `-CapacityEventsFile`, se usa únicamente ese archivo.
2. Sin archivo, se descubren Eventhouse/KQL Databases en workspaces accesibles
   y se consultan eventos oficiales.
3. Si Eventhouse no está disponible, se intenta el semantic model de Capacity
   Metrics y se conserva por separado el diagnóstico de Eventhouse.
4. Si ninguna fuente está disponible, la capacidad queda como no
   evaluable y el resto del assessment continúa.

## Preparar la fuente

1. Usa una cuenta **Capacity Administrator** sobre la capacidad y
   **Contributor** o superior en el workspace de monitoreo.
2. En Fabric Real-Time hub, selecciona **Fabric events**.
3. Crea un Eventstream para **Capacity overview events** y **Capacity operation
   events** para cada capacidad que quieras analizar.
4. Usa una capacidad, Eventstream y destino en la misma región; Capacity Events
   no admite este flujo entre regiones.
5. Enruta los eventos a una KQL Database persistente en Eventhouse y configura
   una retención que cubra la ventana de análisis.
6. Otorga al usuario que ejecuta el assessment al menos rol **Viewer** en el
   workspace y lectura sobre la KQL Database.
7. Asegúrate de incluir `Microsoft.Fabric.Capacity.Summary` para evaluar
   utilización. Los eventos `Microsoft.Fabric.Capacity.State` aportan cambios
   de estado y `Microsoft.Fabric.CapacityOperationEvents.Operation` aporta CU,
   estado de operación y demora por throttling.

Fabric no hace backfill de estos eventos: el período analizable comienza cuando
el Eventstream empieza a capturarlos. Los eventos resumen se emiten en ventanas
de 30 segundos; el assessment los consolida por día antes de aplicar sus reglas.
Los duplicados de la misma ventana resumen se deduplican. El autodiscovery
reconoce tanto tablas que conservan el CloudEvent (`type` + `data`) como tablas
aplanadas con los campos conocidos de Summary, State u Operation.

## Ejecutar con autodiscovery de Eventhouse

La webapp lo habilita por defecto con una ventana de 7 días. Durante la
ejecución puede aparecer un código de dispositivo adicional para autorizar
Eventhouse/KQL. El token se mantiene solamente en memoria.

Desde el runner:

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<CUSTOMER_TENANT_ID>" `
  -ClientId "<APP_CLIENT_ID>" `
  -CapacityEventsLookbackDays 7
```

La ventana permitida es de 1 a 30 días. Para deshabilitar expresamente el
autodiscovery y usar solamente el fallback experimental:

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<CUSTOMER_TENANT_ID>" `
  -ClientId "<APP_CLIENT_ID>" `
  -DisableEventhouseAuto
```

## Ejecutar con un archivo explícito

Desde Azure Cloud Shell PowerShell o una máquina local:

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<CUSTOMER_TENANT_ID>" `
  -ClientId "<APP_CLIENT_ID>" `
  -CapacityEventsFile ".\capacity-events.jsonl"
```

El archivo puede ser un arreglo JSON, un objeto con propiedad `events`, un
CloudEvent individual o JSON Lines. Se asocian eventos por `capacityId` (o por
nombre si falta el ID). El reporte conserva agregados, cantidades y ventana
temporal, pero no copia nombres de workspaces/items ni identidades de los
eventos a Assessment_Data.json.

Se calculan CU% interactivo/background usando `baseCapacityUnits` y el
presupuesto de 30 segundos documentado por Fabric. Para SKU P no se calcula CU%
por prudencia, porque el evento no indica si autoscale está habilitado y Fabric
advierte que el porcentaje no es calculable en ese caso. Los retrasos de
operaciones se informan por separado y un fallo de operación, por sí solo, no
se clasifica como throttling. `Assessment_Data.json` conserva también los
umbrales máximos de interactive delay, interactive rejection y background
rejection por día, una estimación conservadora del tiempo mínimo de recuperación
en minutos y el consumo agregado por tipo de operación, sin conservar nombres
de items ni identidades.

Las métricas del fallback experimental no deben usarse como única evidencia
para sizing. El assessment sigue entregando inventario/configuración y los
otros pilares aunque Eventhouse y Capacity Metrics no estén disponibles.

Cuando Eventhouse está disponible, `Assessment_Report.html` incluye la sección
**Salud de capacidad basada en Eventhouse** con procedencia, período observado,
conteos Summary/State/Operation, throttling, fallos, sobrecarga, CU-seconds,
tendencia diaria de CU y los workloads u operaciones ordenados por mayor consumo.
La tabla muestra Top 10 inicialmente y permite cambiar a Top 25, Top 50 o Todos
directamente en el reporte offline, sin volver a consultar Eventhouse. Los
agregados completos permanecen en `Assessment_Data.json`.

El inventario de workloads conserva exactamente el valor `name` devuelto por la
API administrativa de Fabric/Power BI. Algunos valores son nombres descriptivos
y otros son códigos internos para los que Microsoft no publica una expansión
canónica. El reporte no intenta inferir nombres completos: identifica el origen
del valor y adapta la recomendación según el estado habilitado/deshabilitado y
la existencia de un límite de memoria personalizado.

## Referencias oficiales

- [Capacity overview events](https://learn.microsoft.com/fabric/real-time-hub/explore-fabric-capacity-overview-events)
- [Capacity operation events](https://learn.microsoft.com/fabric/real-time-hub/explore-fabric-capacity-operation-events)
- [Limitaciones de la aplicación Capacity Metrics](https://learn.microsoft.com/fabric/enterprise/metrics-app#considerations-and-limitations)
