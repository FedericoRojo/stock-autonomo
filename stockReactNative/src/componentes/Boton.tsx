import { Pressable, StyleSheet, Text } from "react-native";

import { colores } from "@/estilos";

/**
 * Boton — el `<button>` que React Native no tiene.
 *
 * `Pressable` sólo detecta el toque; el aspecto de botón y el texto adentro
 * (todo texto tiene que ir en un `Text`) son cosa nuestra. `secundario` es el
 * botón con borde, para las acciones que no son el paso siguiente del flujo.
 */
export function Boton({
  titulo,
  onPress,
  deshabilitado = false,
  secundario = false,
}: {
  titulo: string;
  onPress: () => void;
  deshabilitado?: boolean;
  secundario?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: deshabilitado }}
      disabled={deshabilitado}
      onPress={onPress}
      style={({ pressed }) => [
        styles.base,
        secundario ? styles.secundario : styles.principal,
        deshabilitado && (secundario ? styles.secundarioOff : styles.principalOff),
        pressed && styles.apretado,
      ]}
    >
      <Text style={secundario ? styles.textoSecundario : styles.textoPrincipal}>
        {titulo}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderRadius: 6,
    alignItems: "center",
  },
  principal: {
    backgroundColor: colores.principal,
  },
  principalOff: {
    backgroundColor: colores.deshabilitado,
  },
  secundario: {
    borderWidth: 1,
    borderColor: colores.principal,
  },
  secundarioOff: {
    borderColor: colores.borde,
  },
  apretado: {
    opacity: 0.7,
  },
  textoPrincipal: {
    color: "white",
    fontWeight: "bold",
  },
  textoSecundario: {
    color: colores.principal,
    fontWeight: "bold",
  },
});
