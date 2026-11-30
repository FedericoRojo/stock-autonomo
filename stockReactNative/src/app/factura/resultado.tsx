import { router } from "expo-router";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { BarraInferior } from "@/componentes/BarraInferior";
import { Boton } from "@/componentes/Boton";
import { colores, comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";
import { ResultadoFactura } from "@/factura/ResultadoFactura";

/**
 * factura/resultado.tsx — lo que extrajo el modelo, y el paso a confirmar.
 *
 * Las acciones van en una barra fija abajo y no al final de la lista, para
 * que estén a mano en una factura larga. Por eso el `ScrollView` no suma el
 * borde inferior del sistema: lo suma la barra, que es lo que queda abajo.
 */
export default function Resultado() {
  const { resultado, reiniciar } = useFactura();
  const bordes = useSafeAreaInsets();

  function nueva() {
    reiniciar();
    router.dismissTo("/factura");
  }

  if (!resultado) {
    // Sin barra: acá el borde inferior lo suma el propio `ScrollView`.
    return (
      <ScrollView
        contentContainerStyle={[
          comunes.pantallaScroll,
          { paddingBottom: 16 + bordes.bottom },
        ]}
      >
        <Text style={comunes.ayuda}>No hay ninguna factura abierta.</Text>
      </ScrollView>
    );
  }

  return (
    <View style={styles.flex}>
      <ScrollView contentContainerStyle={comunes.pantallaScroll}>
        <ResultadoFactura resp={resultado} />
      </ScrollView>
      <BarraInferior>
        <Boton titulo="Nueva factura" secundario onPress={nueva} />
        {/* Una factura confirmada no se confirma dos veces: el server
            contesta 409 y no hay nada que esta pantalla pueda hacer. */}
        {resultado.estado === "listo" ? (
          <Boton
            titulo="Confirmar →"
            onPress={() => router.push("/factura/confirmar")}
          />
        ) : (
          <Text style={styles.yaConfirmada}>ya confirmada</Text>
        )}
      </BarraInferior>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  yaConfirmada: {
    textAlign: "center",
    color: colores.ok,
    fontWeight: "bold",
  },
});
