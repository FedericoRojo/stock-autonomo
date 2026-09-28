import { StyleSheet } from "react-native";

/**
 * estilos.ts — lo que se repite entre pantallas.
 *
 * No hay CSS ni cascada: cada componente recibe sus estilos a mano, así que lo
 * compartido vive acá y se importa. Lo que es de una sola pantalla queda en su
 * propio `StyleSheet.create`, al pie del archivo.
 */

export const colores = {
  principal: "#1f6feb",
  error: "#b00020",
  ayuda: "#666",
  borde: "#ccc",
  elegido: "#e7f0fd",
  deshabilitado: "#9bb8e8",
  ok: "#1a7f37",
  fondoOk: "#dafbe1",
  fondoAviso: "#fff8c5",
  bordeAviso: "#d4a72c",
  textoAviso: "#9a6700",
  tarjeta: "#f6f8fa",
};

export const comunes = StyleSheet.create({
  pantalla: {
    flex: 1,
    padding: 16,
    gap: 12,
  },
  /** Igual que `pantalla`, pero para el `contentContainerStyle` de un ScrollView:
   *  `flex: 1` lo clavaría al alto de la ventana y no habría nada que scrollear. */
  pantallaScroll: {
    flexGrow: 1,
    padding: 16,
    gap: 12,
  },
  titulo: {
    fontSize: 20,
    fontWeight: "bold",
  },
  ayuda: {
    color: colores.ayuda,
  },
  error: {
    color: colores.error,
  },
});
