@AGENTS.md

## Problemas conocidos de este proyecto

### Rutas tipadas desactualizadas (`.expo/types/router.d.ts`)

`typedRoutes` está activo (`app.json`): `npx expo start` genera la lista de rutas
en `.expo/types/router.d.ts` y TypeScript verifica cada `router.push(...)` contra
ella. En Windows, si se crean archivos con el server corriendo, la regeneración
incremental la arma mal:

- mete como rutas archivos que no son pantallas (`/../estilos`, `/../componentes/Boton`);
- registra `factura/index.tsx` como `/factura/index` en vez de `/factura`.

Síntoma: el editor o `npx tsc --noEmit` marcan errores en rutas que existen
(`Argument of type '"/factura"' is not assignable to parameter of type ...`).
La app funciona igual: es sólo el archivo de tipos.

Arreglo: **reiniciar `npx expo start`**, que genera la lista desde cero. Sin
tocar el server que está corriendo, también sirve levantar uno temporal en otro
puerto unos segundos:

```bash
CI=1 timeout 60 npx expo start --port 8095
```

### Pantallas con `ScrollView`: `pantallaScroll` y el margen inferior

Dos errores que ya pasaron y dejan el final de la página fuera de alcance:

- **`contentContainerStyle` nunca con `comunes.pantalla`**, que tiene `flex: 1`:
  clava el contenido al alto de la ventana y no queda nada que scrollear. Va
  `comunes.pantallaScroll` (`flexGrow: 1`). `comunes.pantalla` es para un `View`.
- **Sumar el borde inferior del sistema.** Android es edge-to-edge en este SDK:
  el contenido llega hasta el borde físico y la barra de navegación (botones o
  gestos) tapa lo último. Con `useSafeAreaInsets()` de
  `react-native-safe-area-context`:

```tsx
const bordes = useSafeAreaInsets();
<ScrollView contentContainerStyle={[comunes.pantallaScroll, { paddingBottom: 16 + bordes.bottom }]}>
```

Si la pantalla tiene acciones fijas abajo (`componentes/BarraInferior`), el
borde lo suma la barra y el `ScrollView` va sin él: lo que queda pegado al
borde es la barra, no la lista.

Ver `src/app/factura/index.tsx` (sin barra) y `src/app/factura/resultado.tsx`
(con barra).
