import { router } from "expo-router";
import { Text, View } from "react-native";

import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";

/**
 * index.tsx — el inicio: elegir qué flujo empezar.
 *
 * `router.push` apila la pantalla nueva encima de ésta, así que el "atrás" de
 * Android vuelve acá. La ruta es el camino del archivo dentro de `src/app/`:
 * `/factura` es `factura/index.tsx`.
 */
export default function Inicio() {
  return (
    <View style={comunes.pantalla}>
      <Text style={comunes.titulo}>¿Qué querés hacer?</Text>
      <Boton titulo="Cargar una factura" onPress={() => router.push("/factura")} />
      <Boton titulo="Chat" secundario onPress={() => router.push("/chat")} />
    </View>
  );
}
