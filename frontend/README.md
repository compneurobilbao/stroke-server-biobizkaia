# Frontend

Esta carpeta contiene la GUI web sencilla en castellano. Está implementada con React y Vite, y se sirve como sitio estático detrás del reverse proxy.

## Responsabilidad

- Mostrar login local y mantener sesión JWT en cliente.
- Listar los casos visibles según permisos (`/cases`, página inicial) y crear casos con su asistente.
- Elegir el análisis (preset o plan de ejecución), lanzar ejecuciones y seguir su estado.
- Permitir descargar resultados e informes cuando estén disponibles y el usuario tenga permiso.
- Mostrar los pasos de cada ejecución y sus logs; cancelar y reanudar ejecuciones.
- Permitir gestión básica de usuarios, estado activo y cuotas para admin.
- Mostrar dashboard operativo para admin.
- Mostrar notificaciones internas y preferencias de correo.

La antigua página de estudios (`/studies`: subida de una imagen T1w, PDF técnico y enlaces públicos de PDF) se eliminó en LEGACY-01.

## Estructura Del Código

- `src/main.tsx`: entry point (router, i18n, styles).
- `src/App.tsx`: providers and routes (`/login`, `/cases`, `/cases/new`, `/cases/:caseId`, runs, `/notifications`, `/admin`, `/about`; any other path redirects to `/cases`).
- `src/api/`: shared API client (`client.ts`: bearer token, 401 handling, `ApiError` with `detail` and optional `code`) and payload types.
- `src/features/auth|cases|notifications|admin/`: one module per feature (pages, components, API calls).
- `src/layout/`: page shell, navigation and language switch.
- `src/shared/`: formatting helpers and message context.
- `src/i18n/`: `react-i18next` setup; catalogues in `locales/en.json` (source) and `locales/es.json`. The language switch is persisted in `localStorage`.
- `src/styles.css`: define el estilo visual de la interfaz.
- `index.html`: punto de entrada HTML de Vite.
- `package.json`: scripts y dependencias frontend.
- `package-lock.json`: versiones resueltas de dependencias frontend para instalaciones reproducibles.
- `eslint.config.js`: configuración de lint compatible con ESLint 9.
- `Dockerfile`: compila el frontend y lo sirve con Nginx.
- `nginx.conf`: configuración mínima para servir la SPA.

## Desarrollo Y Validación

```bash
npm ci
npm run typecheck
npm run lint
npm test
npm run build
```

All dependencies are pinned to exact versions and `package-lock.json` is committed; use `npm ci`. New UI strings go into both catalogues (a test checks that the key sets match).

## Flujo En La UI

1. El usuario inicia sesión contra `/api/auth/login`.
2. La UI guarda el token local, consulta `/api/auth/me` y abre `/cases`.
3. El asistente crea el caso y sube sus entradas por `/api/v1` con `Authorization: Bearer`.
4. El usuario elige el análisis y lanza la ejecución; la UI consulta periódicamente su estado.
5. Si el usuario es `admin`, consulta `/api/admin/dashboard` y lo refresca periódicamente.
6. Las descargas de resultados e informes se hacen con `fetch` autenticado.
7. La UI muestra notificaciones internas y permite activar/desactivar correos de cierre.

## Criterio De Diseño

La interfaz es deliberadamente simple. Incluye login local, casos y ejecuciones por usuario, dashboard operativo, usuarios/cuotas admin y notificaciones. No incluye revisión clínica formal, lotes, pantalla GUI de retención ni flujos hospitalarios futuros.
