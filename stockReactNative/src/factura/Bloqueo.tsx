import { useKeepAwake } from "expo-keep-awake";
import { ActivityIndicator, Modal, StyleSheet, Text, View } from "react-native";

import { comunes } from "@/estilos";

/**
 * Bloqueo — la pantalla tapada mientras el server procesa.
 *
 * `POST /facturas` es sincrónico y hace una llamada al modelo por hoja: son
 * minutos, no segundos. Tapar todo es lo correcto acá y no una comodidad —
 * mientras corre no hay nada válido que tocar, y cambiar el proveedor o las
 * hojas a mitad de camino sólo dejaría la pantalla mintiendo sobre lo que se
 * está procesando.
 *
 * Es un `Modal` y no una vista encima porque así tapa también la barra de
 * arriba (con su flecha "atrás"), y porque su `onRequestClose` es lo que
 * recibe el botón "atrás" de Android: al no hacer nada, el "atrás" queda
 * anulado mientras dura la espera.
 *
 * Se monta sólo mientras se procesa, así que `useKeepAwake` mantiene la
 * pantalla encendida exactamente ese rato. Que el teléfono no se bloquee
 * importa: con la app en segundo plano, Android puede cortar la conexión, y
 * la respuesta —el `id` de la factura— se perdería aunque el server termine.
 */
export function Bloqueo({ hojas }: { hojas: number }) {
  useKeepAwake();

  return (
    <Modal transparent animationType="fade" onRequestClose={() => {}}>
      <View style={styles.fondo}>
        <View style={styles.caja}>
          <ActivityIndicator size="large" />
          <Text style={styles.texto}>
            Procesando {hojas} {hojas === 1 ? "hoja" : "hojas"}…
          </Text>
          <Text style={[comunes.ayuda, styles.centrado]}>
            Una llamada al modelo por hoja. Tarda varios minutos: no salgas de
            la app hasta que termine.
          </Text>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  fondo: {
    flex: 1,
    backgroundColor: "rgba(0, 0, 0, 0.5)",
    alignItems: "center",
    justifyContent: "center",
    padding: 24,
  },
  caja: {
    backgroundColor: "white",
    borderRadius: 8,
    padding: 24,
    gap: 12,
    alignItems: "center",
  },
  texto: {
    fontSize: 18,
    fontWeight: "bold",
  },
  centrado: {
    textAlign: "center",
  },
});
