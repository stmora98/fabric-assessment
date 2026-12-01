# Permisos requeridos

Todos son de **solo lectura**. Ninguno permite crear, modificar ni eliminar recursos.

## Rol de Entra ID / Fabric

La cuenta que inicia sesión debe tener uno de estos roles (asignados por el cliente en
su propio tenant, no algo que este script pueda otorgarse a sí mismo):

- **Fabric Administrator**, o
- **Power BI Administrator** (rol heredado, sigue siendo válido para las APIs admin de
  Fabric/Power BI)

## Scopes delegados (login interactivo)

| Scope | Uso |
|---|---|
| `https://analysis.windows.net/powerbi/api/Tenant.Read.All` | Leer recursos de Power BI Admin API y fallback de tenant settings legado |
| `https://analysis.windows.net/powerbi/api/Capacity.Read.All` | Leer detalle y métricas de capacidades |
| `https://analysis.windows.net/powerbi/api/Dataset.Read.All` | Consultar de forma experimental el semantic model activo de Fabric Capacity Metrics mediante `executeQueries` |
| `https://api.fabric.microsoft.com/Tenant.Read.All` | Leer capacidades, workspaces, items y dominios vía Fabric Admin API |
| `https://api.fabric.microsoft.com/Workspace.Read.All` | Leer items de los workspaces visibles mediante Fabric Core API |
| `https://api.kusto.windows.net/.default` | Solicitar el permiso delegado preconfigurado de Azure Data Explorer para consultar Eventhouse/KQL |
| `openid`, `profile`, `offline_access` | Estándar OIDC para el flujo de login |

La app registration debe tener **Azure Data Explorer > Delegated permissions >
`user_impersonation`** y consentimiento administrativo. El usuario necesita al
menos rol **Viewer** en el workspace y acceso de lectura a la KQL Database que
contiene los eventos. El assessment solicita el token Kusto solamente si
descubre una KQL Database candidata; puede aparecer un código de dispositivo
adicional.

Para preparar la fuente de Capacity Events se necesitan temporalmente permisos
superiores: **Capacity Administrator** sobre la capacidad monitoreada y
**Contributor** o superior en el workspace para crear Eventstream/Eventhouse.
Esos permisos de creación no son necesarios para las corridas posteriores del
assessment; Viewer y lectura KQL son suficientes.

> No se solicita ningún scope `.ReadWrite`. Si una API expone únicamente un scope
> combinado de lectura/escritura, se documenta explícitamente en el módulo que la usa y
> se justifica por qué es la única forma de leer el dato.

## Permisos de aplicación (Service Principal)

El catálogo de **Application permissions** de Power BI Service es más reducido que el
delegado — **`Capacity.Read.All` no existe en modo aplicación**, solo como permiso
delegado. Para Service Principal, agrega únicamente:

| Permiso de aplicación | Uso |
|---|---|
| `Tenant.Read.All` | Cubre recursos de Power BI Admin API vía app-only; los endpoints Fabric requieren permisos Fabric equivalentes |

Pasos:
1. En **API permissions** → **Add a permission** → **Power BI Service** →
   **Application permissions** → selecciona solo `Tenant.Read.All`.
2. **Grant admin consent** para el tenant.
3. Además, el cliente debe habilitar **"Allow service principals to use read-only
   admin APIs"** (o equivalente) en el **Admin Portal de Power BI/Fabric** — sin esto,
   la API rechaza las llamadas aunque el token se emita correctamente.
4. Si el tenant lo requiere, agrega el Service Principal al grupo de seguridad
   especificado en ese ajuste.
5. No existe un recurso independiente llamado **Fabric API** que deba agregarse en
   App registrations. El endpoint `api.fabric.microsoft.com` usa la autorización
   definida por cada operación. Para `GET /v1/workspaces/{id}/items`, Microsoft
   exige que la identidad tenga rol **Viewer** en el workspace. El assessment
   intenta primero esa ruta y, ante `401`, usa como fallback read-only
   `GET /v1.0/myorg/admin/groups/{id}?$expand=reports,datasets,dataflows,dashboards,workbooks`.
   Ese fallback cubre artefactos Power BI, pero no garantiza todos los tipos
   nativos de Fabric. El resultado conserva la fuente utilizada por workspace.

## Endpoints REST usados

| Endpoint | Pilar | Método |
|---|---|---|
| `GET /v1/admin/capacities` (Fabric API) | Capacidad | Listar capacidades del tenant; usa token Fabric |
| `GET /v1.0/myorg/admin/capacities/{id}/workloads` | Capacidad | Cargas de trabajo habilitadas |
| Fabric Capacity Metrics (dataset `executeQueries`) | Capacidad | CU%, throttling, tendencia |
| `GET /v1/admin/workspaces` (Fabric API) | Workspaces | Inventario de workspaces; usa token Fabric |
| `GET /v1/workspaces/{id}/items` (Fabric REST Core) | Workspaces | Items por workspace (requiere rol Viewer en el workspace) |
| `GET /v1/workspaces/{id}/kqlDatabases` (Fabric REST Core) | Capacidad | Descubrir KQL Databases accesibles |
| `POST {queryServiceUri}/v1/rest/mgmt` | Capacidad | Ejecutar únicamente `.show database {database} schema as json` para detectar tablas compatibles |
| `POST {queryServiceUri}/v1/rest/query` | Capacidad | Consultar eventos oficiales con KQL, ventana temporal y columnas limitadas |
| `GET /v1.0/myorg/admin/groups/{id}` con `$expand` | Workspaces | Fallback read-only de artefactos Power BI sin asignar Viewer |
| `GET /v1.0/myorg/admin/groups` con `$expand=users` | Seguridad | Roles/miembros por workspace |
| `GET /v1/admin/tenantsettings` (Fabric API) | Gobierno | Configuración de tenant (export, sharing, endorsement, audit) |
| `GET /v1/admin/capacities/delegatedTenantSettingOverrides` (Fabric API) | Gobierno | Overrides por capacidad |
| `GET /v1.0/myorg/admin/gateways` | Conectividad | Gateways registrados |
| `GET /v1/admin/domains` (Fabric API) | Workspaces/Gobierno | Dominios y sub-dominios |
| `GET /v1.0/myorg/admin/capacities/refreshables` | Técnico (Nivel 2) | Salud agregada de refrescos: conteos, fallos, duración y tamaño |

## Qué este script **nunca** hace

- No llama a `PUT`/`PATCH`/`DELETE` ni a endpoints de creación o actualización.
  Kusto requiere `POST` para sus endpoints de consulta; el assessment solo envía
  una consulta temporal de eventos y el comando de metadatos `.show database
  {database} schema as json`.
- No modifica tenant settings, roles, capacidades ni workspaces.
- No exporta datos de negocio/contenido de los reportes — solo metadatos operativos
  (nombres, tipos, fechas, configuración, métricas de capacidad).
- No persiste tokens ni credenciales en disco.
