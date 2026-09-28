import { StyleSheet, Text, View } from "react-native";

/**
 * index.tsx — la pantalla inicial, por ahora vacía.
 *
 * Sólo prueba que el teléfono, la PC y Expo se hablan. No hay `<div>` ni CSS:
 * `View` es la caja, `Text` es el único lugar donde puede ir texto, y los
 * estilos son objetos de `StyleSheet.create`.
 */
export default function Inicio() {
  return (
    <View style={styles.contenedor}>
      <Text style={styles.titulo}>hola</Text>
      <Text>stockReactNative — etapa 0</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
  },
  titulo: {
    fontSize: 32,
    fontWeight: "bold",
  },
});
