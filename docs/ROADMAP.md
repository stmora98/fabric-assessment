# Roadmap de evolución

Última actualización: 23 de octubre de 2026.

Este documento preserva la dirección acordada para próximas sesiones. Las
versiones indican una secuencia objetivo y pueden ajustarse según validaciones
con clientes.

## Principios permanentes

- Herramienta independiente desarrollada por un Solution Engineer; no es un
  producto, servicio, certificación ni assessment oficial de Microsoft.
- Ejecución local, APIs autorizadas de solo lectura y cero operaciones de
  creación, modificación o eliminación sobre el tenant.
- Sin telemetría propia ni envío de metadatos o resultados al autor o a un
  servicio externo de recolección.
- Los resultados permanecen bajo custodia del cliente u operador.
- No consultar contenido de negocio cuando una señal administrativa u
  operativa sea suficiente.
- Mantener mínimo privilegio. Las capacidades que requieran Microsoft Graph,
  Purview u otros permisos deben ser módulos opcionales.
- Mostrar explícitamente cobertura, procedencia, limitaciones y controles no
  evaluables; nunca convertir ausencia de evidencia en una conclusión positiva.
- El Health Score es un indicador propio de postura del tenant. No debe
  presentarse como score WAF, certificación Microsoft ni garantía de go-live.

## Modelo de evolución

La experiencia evolucionará en tres niveles:

1. **Tenant Posture automatizado:** inventario, configuración, higiene y salud
   operativa basada en APIs.
2. **Go-Live / WAF Workload Readiness:** contexto declarado por el cliente,
   criticidad, owners, SLO, RTO/RPO, regiones y controles de preparación.
3. **Deep Technical Assessment opcional:** análisis especializado de capacidad,
   rendimiento, seguridad, red, costos y dependencias.

## Próxima release candidate

- Incluir el aviso visible de herramienta independiente en webapp, reporte
  completo, resumen ejecutivo y resumen para stakeholders.
- Mantener la declaración de privacidad/no telemetría en una única plantilla
  compartida.
- Validar el aviso en desktop, móvil y salida imprimible.

## v2.1: Go-Live Readiness Matrix

Agregar una vista separada del Health Score, organizada por:

- Gobierno.
- Capacidad.
- Activos.
- Supervisión.

Cada control tendrá uno de estos estados:

- Listo.
- Requiere atención.
- Bloqueante.
- No evaluable.
- No aplica.

La matriz debe incluir evidencia, procedencia, período observado y siguiente
acción. No debe usar únicamente rojo/verde ni interpretar falta de datos como
cumplimiento.

También se agregará un mapeo WAF informativo sin modificar inicialmente el
Health Score.

## v2.2: higiene basada en actividad

- Workspaces vacíos.
- Workspaces posiblemente huérfanos.
- Dashboards, reports y semantic models inactivos.
- Diferenciar ausencia de modificaciones de ausencia de uso.
- Ownership operativo y último uso conocido.
- Comparación histórica entre ejecuciones.

Estas reglas deben correlacionar inventario con Activity Events y usar ventanas
configurables. Un recurso no debe clasificarse como inactivo basándose solo en
su fecha de modificación.

## v2.3: capacidad y rendimiento avanzados

- Operaciones de larga duración.
- Operaciones y workloads que más contribuyen al throttling.
- Atribución conservadora de overloaders.
- Modelos semánticos de crecimiento rápido.
- Correlación entre CU, duración, fallos y ventanas de saturación.
- Tendencias entre varias ejecuciones.
- Recomendaciones de sizing sustentadas por evidencia y nivel de confianza.

Eventhouse será la fuente principal. Debe preservarse la minimización de datos:
no guardar nombres de items o identidades cuando los agregados sean suficientes.

## v2.4: supervisión opcional

- Usuarios y licencias inactivas.
- Embed codes.
- Personal gateways.
- Identidades o propietarios que ya no existen.
- Controles ampliados de Purview, red y seguridad.
- Señales FinOps: licencias, almacenamiento, reservas, presupuestos y
  showback/chargeback.

Estas funciones no formarán parte del permiso mínimo. Se habilitarán como
módulos opcionales con consentimiento, documentación y diagnóstico separados.

## v3.0: assessment centrado en workloads

- Selección de workloads críticos.
- Owner técnico y de negocio.
- Clasificación de criticidad.
- SLO/SLA.
- RTO/RPO.
- Dependencias internas y externas.
- Estrategia de regiones y recuperación.
- Entornos dev/test/prod y controles de despliegue.
- Evidencia de pruebas, monitoreo, alertas y runbooks.
- Readiness por workload y rollup del tenant.

Un posible WAF Readiness Score solo se considerará después de validar el modelo,
la evidencia y los controles con clientes. Permanecerá separado del Health
Score de postura.

## Cobertura actual reutilizable

La implementación actual ya aporta señales para:

- Tenant settings, dominios y auditoría.
- Administración de workspaces y exceso de administradores.
- Workspaces personales o posiblemente inactivos.
- Inventario de tipos de activos Fabric.
- Throttling, sobrecarga, CU y consumo por operación mediante Eventhouse.
- Fallos, lentitud, antigüedad y tamaño de refreshables.
- Gateways y resiliencia básica.
- Git, deployment pipelines, historial y diagnóstico.

La cobertura de Git y deployment pipelines se presenta en una sección visible
de **ALM y control de cambios**, diferenciando GitHub/Azure DevOps, promoción
entre ambientes y fuentes no evaluables. La siguiente evolución debe permitir
declarar qué workspaces son críticos para medir cobertura requerida, en lugar de
suponer que todos los workspaces deben integrarse con Git.

Estas señales deben reutilizarse en la matriz de readiness en lugar de crear
reglas duplicadas.

## Referencias del proyecto

- [Módulos y controles](MODULES.md)
- [Capacity Events y Eventhouse](CAPACITY-METRICS.md)
- [Privacidad](PRIVACIDAD.md)
- [Permisos](PERMISSIONS.md)
