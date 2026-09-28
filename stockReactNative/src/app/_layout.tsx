import { Stack } from "expo-router";

/**
 * _layout.tsx — el navegador raíz.
 *
 * En expo-router cada archivo de `src/app/` es una pantalla y cada `_layout.tsx`
 * decide cómo se navega entre las de su carpeta. Un `Stack` apila pantallas: ir a
 * una la pone arriba, y el botón "atrás" de Android saca la de arriba.
 */
export default function RootLayout() {
  return <Stack screenOptions={{ title: "stock" }} />;
}
