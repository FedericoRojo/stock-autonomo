import { StyleSheet, Text, View } from "react-native";

import { colores, comunes } from "@/estilos";
import type { ResumenConfirmacion } from "@/tipos";

/**
 * ResumenConfirmada — lo que quedó escrito.
 *
 * Los dos números del final no son adorno: `via_alias` es cuántos renglones
 * resolvió el alias exacto sin llegar al texto, y `en_top_k` cuántos eligieron
 * algo que el sistema había propuesto. Son la materia prima de la curva de
 * aprendizaje, y verlos acá es la forma de mirar si el sistema mejora factura a
 * factura sin salir a consultar la base.
 */

const FILAS: { campo: keyof ResumenConfirmacion; titulo: string }[] = [
  { campo: "renglones", titulo: "renglones" },
  { campo: "nuevos", titulo: "productos creados" },
  { campo: "descartados", titulo: "descartados" },
  { campo: "via_alias", titulo: "por alias" },
  { campo: "en_top_k", titulo: "en el top-k" },
];

export function ResumenConfirmada({ resumen }: { resumen: ResumenConfirmacion }) {
  return (
    <View style={styles.contenedor}>
      <View style={styles.filaId}>
        <Text selectable style={styles.id}>
          {resumen.id}
        </Text>
        <Text style={styles.estado}>confirmada</Text>
      </View>

      <View style={styles.tarjeta}>
        {FILAS.map((f) => (
          <View key={f.campo} style={styles.fila}>
            <Text style={comunes.ayuda}>{f.titulo}</Text>
            <Text style={styles.valor}>{String(resumen[f.campo])}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 12,
  },
  filaId: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 8,
  },
  id: {
    fontFamily: "monospace",
    fontSize: 15,
  },
  estado: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 10,
    overflow: "hidden",
    fontSize: 12,
    fontWeight: "bold",
    backgroundColor: colores.fondoOk,
    color: colores.ok,
  },
  tarjeta: {
    padding: 12,
    borderRadius: 6,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
    backgroundColor: colores.tarjeta,
  },
  fila: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingVertical: 6,
  },
  valor: {
    fontWeight: "bold",
    fontSize: 16,
  },
});
