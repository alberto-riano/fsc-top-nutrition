# Changelog

Todas las novedades relevantes de TraCoach (FSC Top Nutrition). Sigue
[Semantic Versioning](https://semver.org/lang/es/).

## Sin versión

### Añadido
- **Centros** (`centers`): cada usuario pertenece a un centro y solo ve a sus
  clientes, productos, ejercicios y tests propios. Lo que ya existía pasa al
  primer centro. `/admin/` es solo para la plataforma (superusuario).
- **Panel de la plataforma** (`/plataforma/`): con el mismo login, una cuenta de
  administración sin centro ve todos los centros, los crea, invita a sus
  entrenadores y los personaliza (logo, color, contacto y horario).
- La web se pinta con el logo y el color del centro, y la API se los da a la app.

### Seguridad
- `/admin/` y el panel son solo para cuentas de administración sin centro.
- Los PDFs y las fotos dejan de ser públicos: pasan por vistas con permisos, y la
  app recibe enlaces firmados que caducan a las 12 h.

## [1.0.0] - 2026-07-29

Primera versión. App single-tenant de seguimiento de entrenamiento personal.

### Añadido
- **Cuentas** (`accounts`): usuario custom con login por email (case-insensitive),
  roles entrenador/cliente, backend de autenticación por email, perfil editable,
  cambio de contraseña, recuperación de contraseña e invitación por enlace para
  que el cliente establezca su contraseña.
- **Clientes** (`clients`): perfil 1:1 con el usuario, tipos de perfil
  (completo/básico/futbolista) que condicionan las secciones visibles, objetivo,
  notas internas privadas, datos de futbolista (nacimiento, posición, tutor) y
  buscador con filtros.
- **Bonos y sesiones** (`bonos`): bonos con sesiones totales/precio/caducidad,
  sesiones que descuentan automáticamente (contador derivado del número de
  sesiones), estados derivados (activo/agotado/caducado/archivado), «Marcar sesión
  de hoy» en 2 clics, y borrado que restaura el contador.
- **Métricas** (`metrics`): composición corporal, PRs de fuerza y tests de
  resistencia con catálogos de ejercicios y tests ampliables desde el admin;
  gráficas de evolución y récords destacados.
- **Planes** (`plans`): rutinas y planes de alimentación en texto y/o PDF, con
  archivado del anterior y descarga protegida por permisos.
- **Panel** (`dashboard`): panel del entrenador (métricas, avisos de bonos por
  agotar/caducar, clientes) y portal del cliente (bono activo con anillo de
  progreso, evolución y accesos a progreso/bonos/planes).
- **Diseño**: tema oscuro verde/negro con Tailwind (paleta `brand` centralizada),
  Alpine.js self-hosted, gráficas propias sobre `<canvas>` (sin CDN) y PWA
  instalable (manifest + icono).
- **Operación**: `setup.sh` (provisión completa de EC2, idempotente), `deploy.sh`
  (pull + backup + migrate + restart + health check), `seed_demo` (3 clientes de
  ejemplo con historial) y tests de los flujos críticos.
