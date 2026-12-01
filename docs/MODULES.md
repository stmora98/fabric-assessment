# Módulos del assessment

El assessment ejecuta una recolección read-only y después aplica checks sobre
cinco pilares. Cada hallazgo incluye pilar, severidad, evidencia, recurso
afectado y recomendación.

## Flujo general

```text
Autenticación
    ↓
Recolección de metadata Fabric/Power BI
    ↓
Checks por pilar
    ↓
Health Score y Plan de Acción
    ↓
Reportes HTML, DOCX, JSON y CSV
```

### Health Score ponderado por controles

El Health Score parte de 100 puntos distribuidos entre seis pilares:
Capacity 20, Workspaces 15, Security 25, Connectivity 10, Governance 15 y
Technical Health 15. Cada riesgo accionable referencia un control con un peso
explícito dentro de su pilar. Un hallazgo `warning` descuenta 60% del peso del
control y un `critical` descuenta 100%.

Varios hallazgos asociados al mismo control aplican solamente la severidad más
alta, evitando que el número de recursos duplique artificialmente la
penalización. La cobertura de fuentes y el carácter provisional del resultado
se presentan por separado del puntaje. Capacity Events obtenidos por archivo o
Eventhouse pueden alimentar los controles; las métricas directas experimentales
de Capacity Metrics siguen siendo informativas y no intervienen en el cálculo.

Para confiabilidad de refrescos se requieren al menos cinco ejecuciones
observadas antes de asignar severidad crítica. Una tasa alta en una muestra
menor se reporta como `warning` con la limitación de muestra explícita.

| Pilar | Peso | Controles |
|---|---:|---|
| Capacity | 20 | Continuidad administrativa 4; sobrecarga 4; throttling 4; utilización 5; balance de workloads 2; autoscale 1 |
| Workspaces | 15 | Asignación a capacidad 4; administradores 4; ciclo de vida 3; nombres 2; dominios 2 |
| Security | 25 | Administración mediante grupos 10; sensitivity labels 8; compartición externa 7 |
| Connectivity | 10 | Salud de gateways 6; resiliencia 4 |
| Governance | 15 | Controles base 5; auditoría 5; Git 2; deployment pipelines 3 |
| Technical Health | 15 | Confiabilidad de refrescos 7; duración 4; actualidad 2; tamaño 2 |

## Pilares evaluados

### `checks/capacity.py`

Evalúa capacidades, SKU, estado, cargas de trabajo, utilización disponible,
throttling y señales de sizing. Puede incorporar tendencias de CU% cuando se
proporcionan Capacity Events por archivo o Eventhouse. Capacity Metrics se
mantiene como fallback experimental.

### `checks/workspaces.py`

Evalúa inventario y estructura de workspaces, convenciones de nombres,
dominios, workspaces personales u huérfanos, tipos de items, actividad y
asociación con capacidades.

### `checks/security.py`

Evalúa administradores y miembros, roles por workspace, uso de grupos,
service principals, sharing externo, sensibilidad y configuraciones
relacionadas con exposición de información.

### `checks/connectivity.py`

Evalúa gateways, conexiones y metadata de conectividad disponible mediante las
APIs administrativas. Puede identificar dependencias híbridas, shortcuts y
señales de conectividad incompleta.

> La validación física de una ruta privada o de red requiere ejecutar pruebas
> desde la red del cliente; las APIs administrativas no pueden demostrar por sí
> solas toda la ruta de red.

### `checks/governance.py`

Evalúa tenant settings, exportación, sharing, endorsement, auditoría,
workspaces sin owner, lifecycle, Git/ALM, deployment pipelines y lineage
cuando la metadata está disponible.

### `checks/technical.py` (Nivel 2, incluido)

Evalúa la salud técnica de refrescos de datasets y dataflows: tasa de fallos,
duración promedio, elementos sin refresco reciente y tamaño. Solo se ejecuta
en cada ejecución estándar del assessment. Ver
[`docs/TECHNICAL-ASSESSMENT.md`](TECHNICAL-ASSESSMENT.md) para el detalle
completo (alcance, permisos, pacing recomendado y ventana de ejecución).

### Preparación arquitectónica

El resumen ejecutivo incluye una evaluación orientativa alineada con el Cloud
Adoption Framework. Cada criterio informa estado, evidencia y cómo cumplirlo o
qué dato falta para evaluarlo. La asignación de workspaces compartidos a
dominios se verifica con la metadata recolectada; regiones aprobadas, alcance
de Git/pipelines, Disaster Recovery y semántica compartida requieren políticas
o decisiones del cliente. “No evaluable” no significa “No cumple”. Estos
criterios no alteran automáticamente el Health Score y CAF no se presenta como
una certificación normativa.

## Módulos de soporte

| Módulo | Función |
|---|---|
| `auth.py` | Login interactivo, device code y service principal |
| `fabric_api.py` | Cliente read-only para APIs Fabric/Power BI |
| `collector.py` | Orquesta la recolección del snapshot |
| `findings.py` | Normaliza hallazgos y calcula severidad/score |
| `rules.py` | Umbrales y reglas del assessment |
| `roadmap.py` | Clasifica acciones por impacto y esfuerzo |
| `history.py` | Compara corridas anteriores |
| `report.py` | Genera todos los formatos de salida |
| `webapp.py` | Interfaz local opcional |
| `checkpoint.py` | Permite reanudar una recolección interrumpida |

## Seguridad y límites

- No se ejecutan operaciones de escritura sobre el tenant.
- No se descargan contenidos de reportes o modelos de negocio.
- Los tokens no se guardan entre ejecuciones.
- La conectividad evaluada se limita a la metadata expuesta por las APIs y a
  cualquier prueba adicional ejecutada desde la red del cliente.
