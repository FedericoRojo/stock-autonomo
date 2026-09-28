import { router } from "expo-router";
import { Text, View } from "react-native";

import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";

/**
 * factura/confirmada.tsx — el resumen de lo que se escribió. Provisoria.
 *
 * "Nueva factura" vacía el Context y vuelve al primer paso con `dismissTo`,
 * que saca del Stack todo lo que está encima de esa pantalla en vez de apilar
 * otra copia: así el "atrás" desde ahí vuelve al Inicio y no a esta factura.
 */
export default function Confirmada() {
  const { reiniciar } = useFactura();

  function nueva() {
    reiniciar();
    router.dismissTo("/factura");
  }

  return (
    <View style={comunes.pantalla}>
      <Text style={comunes.ayuda}>Acá va a ir el resumen de la confirmación.</Text>
      <Boton titulo="Nueva factura" onPress={nueva} />
    </View>
  );
}
