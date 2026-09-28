import { Stack } from "expo-router";

import { FacturaProvider } from "@/factura/contexto";

/**
 * _layout.tsx — el navegador raíz.
 *
 * En expo-router cada archivo de `src/app/` es una pantalla y cada `_layout.tsx`
 * decide cómo se navega entre las de su carpeta. Un `Stack` apila pantallas: ir a
 * una la pone arriba, y el botón "atrás" de Android saca la de arriba.
 *
 * Es UN solo Stack para toda la app, con las pantallas de `factura/` adentro. Un
 * Stack anidado para `factura/` parecía más prolijo, pero su primera pantalla
 * pierde la flecha "atrás" del header: la flecha es del Stack de adentro, que
 * no tiene a dónde volver, y el Inicio está en el de afuera.
 *
 * Por eso el `FacturaProvider` envuelve todo desde acá, y no desde un layout de
 * `factura/`. Los `Stack.Screen` sólo ponen títulos y opciones: aunque no
 * estuvieran, cada archivo de `src/app/` seguiría siendo una ruta.
 */
export default function RootLayout() {
  return (
    <FacturaProvider>
      <Stack>
        <Stack.Screen name="index" options={{ title: "stock" }} />
        <Stack.Screen name="chat" options={{ title: "Chat" }} />
        <Stack.Screen name="factura/index" options={{ title: "Nueva factura" }} />
        <Stack.Screen name="factura/resultado" options={{ title: "Resultado" }} />
        <Stack.Screen
          name="factura/confirmar"
          options={{ title: "Confirmar renglones" }}
        />
        {/* Sin flecha "atrás": lo que había detrás era la pantalla de confirmar,
            y una factura no se confirma dos veces. */}
        <Stack.Screen
          name="factura/confirmada"
          options={{ title: "Factura confirmada", headerBackVisible: false }}
        />
      </Stack>
    </FacturaProvider>
  );
}
