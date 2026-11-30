import { Children, type ReactNode } from "react";
import { StyleSheet, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { colores } from "@/estilos";

/**
 * BarraInferior — las acciones de una pantalla, fijas abajo.
 *
 * Va DEBAJO del `ScrollView`, no adentro: así "Confirmar" está a mano aunque
 * la factura tenga cuarenta renglones. Como es lo último de la pantalla, es la
 * barra la que suma el borde inferior del sistema (la barra de navegación de
 * Android, que con edge-to-edge taparía los botones); el `ScrollView` de
 * arriba ya no lo necesita.
 *
 * Los hijos se reparten el ancho en partes iguales.
 */
export function BarraInferior({ children }: { children: ReactNode }) {
  const bordes = useSafeAreaInsets();

  return (
    <View style={[styles.barra, { paddingBottom: 12 + bordes.bottom }]}>
      {Children.map(children, (hijo) =>
        hijo ? <View style={styles.hijo}>{hijo}</View> : null,
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  barra: {
    flexDirection: "row",
    gap: 8,
    paddingHorizontal: 16,
    paddingTop: 12,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colores.borde,
    backgroundColor: "white",
  },
  hijo: {
    flex: 1,
    justifyContent: "center",
  },
});
