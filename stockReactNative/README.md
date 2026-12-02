# stockReactNative

La app del celular de [stock-autonomo](../README.md). Desde la pantalla de
inicio se elige uno de dos flujos: **cargar una factura** o **el chat**. Toda la
lógica está en el backend de [`stock/`](../stock/README.md); la app saca las
fotos, muestra lo que devuelve el server y manda lo que decide la persona.

Hecha con Expo (SDK 57), expo-router y TypeScript, sin librerías de UI aparte:
los estilos son `StyleSheet` de React Native.

## Pantallas

Cada archivo de `src/app/` es una pantalla (expo-router), y todas viven en un
solo `Stack`.

| Ruta | Qué hace |
|---|---|
| `index` | El inicio: elegir cargar una factura o abrir el chat. |
| `factura/` | Elegir el proveedor, sacar las fotos de las hojas en orden y mandarlas (`POST /facturas`). |
| `factura/resultado` | Lo que leyó el modelo, renglón por renglón. |
| `factura/confirmar` | Para cada renglón, el producto que propone el sistema, otros candidatos, buscar a mano o crear uno nuevo con sus atributos. Se confirma todo junto. |
| `factura/confirmada` | El resumen de lo que se escribió en la base. |
| `chat` | Un chat tipo WhatsApp contra el sistema de búsqueda. Las listas se contestan escribiendo ("la 2", "la verde"). **Resetear** empieza una conversación nueva. |

La factura en curso vive en un Context (`src/factura/contexto.tsx`), porque
cada paso es una pantalla aparte. La conversación del chat vive en el server:
la pantalla sólo muestra las burbujas.

## Cómo encuentra al server

No hace falta configurar ninguna IP. La app usa la misma PC desde la que Expo
le sirvió el bundle, en el puerto 8000, así que sigue andando al cambiar de
wifi (ver `urlServer` en `src/api.ts`).

Para apuntar a un server que no corre en esa PC está `EXPO_PUBLIC_API_URL` en
un `.env.local` (ver `.env.example`). Cambiarlo pide un reload completo de la
app.

## Correr

Con el backend de `stock/` levantado y escuchando en todas las interfaces
(`uvicorn app.main:app --reload --host 0.0.0.0`):

```bash
npm install
npx expo start        # y escanear el QR con Expo Go
```

- **Expo Go tiene que ser de la misma versión del SDK** (57). Si no coincide,
  la app no abre.
- **Por cable, si el wifi no deja llegar a la PC:** `adb reverse tcp:8081
  tcp:8081` y `adb reverse tcp:8000 tcp:8000` (el bundle y el server), y
  arrancar Expo con `--localhost`. Así el `localhost` del teléfono es la PC.
  En Windows hace falta además que Metro escuche en IPv4:

  ```powershell
  $env:NODE_OPTIONS="--dns-result-order=ipv4first"; npx expo start --localhost
  ```

```bash
npx expo lint         # lint
npx tsc --noEmit      # chequeo de tipos
```

## Estructura

```
src/
  app/           las pantallas (las rutas de la tabla de arriba)
  factura/       los componentes y la lógica del flujo de carga
                 (captura de fotos, Context, renglones, formulario de atributos)
  chat/          la burbuja del chat
  componentes/   lo compartido: botón, barra inferior fija, el manejo
                 del teclado en los formularios
  api.ts         las llamadas al server: `fetch` y los errores de FastAPI legibles
  tipos.ts       los tipos de las respuestas del server
  estilos.ts     los estilos comunes
```
