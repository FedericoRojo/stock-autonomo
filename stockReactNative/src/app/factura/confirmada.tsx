import { router } from "expo-router";
import { ScrollView, StyleSheet, Text, View } from "react-native";

import { BarraInferior } from "@/componentes/BarraInferior";
import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";
import { ResumenConfirmada } from "@/factura/ResumenConfirmada";

/**
 * factura/confirmada.tsx — el resumen de lo que se escribió.
 *
 * "Nueva factura" vacía el Context y vuelve al primer paso con `dismissTo`,
 * que saca del Stack todo lo que está encima de esa pantalla en vez de apilar
 * otra copia: así el "atrás" desde ahí vuelve al Inicio y no a esta factura.
 */
export default function Confirmada() {
  const { resumen, reiniciar } = useFactura();

  function nueva() {
    reiniciar();
    router.dismissTo("/factura");
  }

  return (
    <View style={styles.flex}>
      <ScrollView contentContainerStyle={comunes.pantallaScroll}>
        {resumen ? (
          <ResumenConfirmada resumen={resumen} />
        ) : (
          <Text style={comunes.ayuda}>No hay ninguna confirmación reciente.</Text>
        )}
      </ScrollView>
      <BarraInferior>
        <Boton titulo="Nueva factura" onPress={nueva} />
      </BarraInferior>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
});
