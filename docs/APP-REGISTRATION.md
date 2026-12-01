# Checklist de app registration para el cliente

La app registration es el único paso administrativo previo en el tenant del
cliente. El assessment usa permisos delegados y de solo lectura.

## Crear o aprobar la aplicación

1. Abrir **Microsoft Entra ID > App registrations**.
2. Crear una aplicación o aprobar la aplicación corporativa del operador.
3. Seleccionar **Accounts in any organizational directory** si se utilizará
   con varios tenants.
4. Copiar el **Application (client) ID**.
5. En **API permissions**, agregar **Power BI Service > Delegated permissions**:
   - `Tenant.Read.All`
   - `Capacity.Read.All`
   - `Dataset.Read.All`
6. Agregar **Azure Data Explorer > Delegated permissions >
   `user_impersonation`**. Se utiliza únicamente cuando el assessment descubre
   un Eventhouse/KQL Database candidato. Si no aparece en la lista inicial,
   selecciona **APIs my organization uses** y busca **Azure Data Explorer**.
7. El runner solicita durante el login los scopes Fabric REST
   `Tenant.Read.All` y `Workspace.Read.All` para
   `https://api.fabric.microsoft.com`. No busques ni agregues un recurso
   independiente llamado "Fabric API" en **API permissions**.
8. Pulsar **Grant admin consent** para el tenant.
9. Mantener habilitado el flujo de cliente público si se utilizará login
   interactivo o device code.

## Validación antes de ejecutar

- El Client ID es un GUID de la aplicación aprobada.
- El consentimiento administrativo de los tres permisos delegados de Power BI
  y `user_impersonation` de Azure Data Explorer aparece como concedido.
- El usuario que iniciará sesión tiene rol Fabric Administrator o Power BI
  Administrator.
- Las políticas de Conditional Access permiten el inicio de sesión.
- No se requiere crear un client secret para la ejecución interactiva por
  device code.
- El usuario tiene al menos rol Viewer en el workspace donde se almacenan los
  Capacity Events y acceso de lectura a la KQL Database.
- El Eventstream y la KQL Database ya contienen Capacity Events dentro de la
  ventana que se analizará; el assessment no crea esta infraestructura.

## Seguridad

- Nunca usar el Client ID de una aplicación de primera parte de Microsoft.
- Nunca incluir secretos en argumentos, scripts o repositorios.
- Para automatización app-only, usar un flujo separado con service principal,
  certificado/Key Vault y permisos de aplicación aprobados por el cliente.
