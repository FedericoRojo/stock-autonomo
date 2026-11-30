import { StyleSheet, Text, View } from "react-native";

import { colores } from "@/estilos";

/**
 * Burbuja — un mensaje del chat.
 *
 * El cliente, a la derecha y en el azul de la app; β, a la izquierda y en gris,
 * con lo que tardó debajo (es parte de lo que se mide en la etapa 6). Un error
 * va a la izquierda, en rojo: es el server el que no pudo contestar.
 *
 * El texto de β trae saltos de línea (la lista numerada) y un `Text` los
 * respeta tal cual.
 */
export type Mensaje =
  | { tipo: "cliente"; texto: string }
  | { tipo: "sistema"; texto: string; latencia_s: number }
  | { tipo: "error"; texto: string };

export function Burbuja({ mensaje }: { mensaje: Mensaje }) {
  const cliente = mensaje.tipo === "cliente";
  return (
    <View style={[styles.fila, cliente ? styles.derecha : styles.izquierda]}>
      <View
        style={[
          styles.burbuja,
          cliente && styles.cliente,
          mensaje.tipo === "sistema" && styles.sistema,
          mensaje.tipo === "error" && styles.error,
        ]}
      >
        <Text
          selectable
          style={[styles.texto, cliente && styles.textoCliente,
            mensaje.tipo === "error" && styles.textoError]}
        >
          {mensaje.texto}
        </Text>
      </View>
      {mensaje.tipo === "sistema" && (
        <Text style={styles.latencia}>{segundos(mensaje.latencia_s)}</Text>
      )}
    </View>
  );
}

/** 2.1 → "2,1 s". */
function segundos(s: number): string {
  return `${s.toFixed(1).replace(".", ",")} s`;
}

const styles = StyleSheet.create({
  fila: {
    maxWidth: "85%",
    gap: 2,
  },
  derecha: {
    alignSelf: "flex-end",
    alignItems: "flex-end",
  },
  izquierda: {
    alignSelf: "flex-start",
    alignItems: "flex-start",
  },
  burbuja: {
    borderRadius: 12,
    paddingHorizontal: 12,
    paddingVertical: 8,
  },
  cliente: {
    backgroundColor: colores.principal,
  },
  sistema: {
    backgroundColor: colores.tarjeta,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
  },
  error: {
    backgroundColor: "#fdecee",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.error,
  },
  texto: {
    fontSize: 16,
  },
  textoCliente: {
    color: "white",
  },
  textoError: {
    color: colores.error,
  },
  latencia: {
    fontSize: 12,
    color: colores.ayuda,
  },
});
