import { router } from "expo-router";
import { Text, View } from "react-native";

import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";

/**
 * factura/resultado.tsx — lo que extrajo el modelo. Provisoria (etapa 2).
 *
 * Por ahora sólo prueba que el Context cruza pantallas: el proveedor se eligió
 * en la anterior y se lee acá. En la etapa 4 muestra los renglones.
 */
export default function Resultado() {
  const { proveedor } = useFactura();

  return (
    <View style={comunes.pantalla}>
      <Text>Proveedor elegido: {proveedor?.nombre ?? "(ninguno)"}</Text>
      <Text style={comunes.ayuda}>Acá van a ir los renglones extraídos.</Text>
      <Boton
        titulo="Confirmar renglones →"
        onPress={() => router.push("/factura/confirmar")}
      />
    </View>
  );
}
