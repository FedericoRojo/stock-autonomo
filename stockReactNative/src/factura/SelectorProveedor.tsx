import { Pressable, StyleSheet, Text, View } from "react-native";

import { colores, comunes } from "@/estilos";
import type { Proveedor } from "@/tipos";

/**
 * La lista de proveedores, para elegir uno.
 *
 * Es una lista y no un campo de texto a propósito: el `id` que se elige acá es
 * media clave de matching —`(proveedor_id, codigo)` es lo que reconoce un
 * producto ya visto—, así que "Dist. X" tipeado en lugar de "Distribuidora X"
 * no sería un typo sino un proveedor nuevo, con el catálogo vacío y sin ninguno
 * de los alias aprendidos. Por eso tampoco hay un "crear proveedor": el server
 * lo expone, pero dárselo a esta pantalla invita justamente a eso.
 *
 * En la web eran radio buttons; React Native no los tiene, así que cada fila es
 * un `Pressable` y la elegida se marca con el fondo y el "●".
 */
export function SelectorProveedor({
  proveedores,
  elegido,
  onElegir,
  deshabilitado = false,
}: {
  proveedores: Proveedor[];
  elegido: number | null;
  onElegir: (p: Proveedor) => void;
  deshabilitado?: boolean;
}) {
  if (proveedores.length === 0) {
    return <Text style={comunes.ayuda}>No hay proveedores cargados en la base.</Text>;
  }

  return (
    <View accessibilityRole="radiogroup" style={styles.lista}>
      {proveedores.map((p) => {
        const esElegido = p.id === elegido;
        return (
          <Pressable
            key={p.id}
            accessibilityRole="radio"
            accessibilityState={{ checked: esElegido, disabled: deshabilitado }}
            disabled={deshabilitado}
            onPress={() => onElegir(p)}
            style={[styles.fila, esElegido && styles.filaElegida]}
          >
            <Text style={styles.marca}>{esElegido ? "●" : "○"}</Text>
            <Text style={styles.nombre}>{p.nombre}</Text>
            <Text style={comunes.ayuda}>{p.clave}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  lista: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
    borderRadius: 6,
    overflow: "hidden",
  },
  fila: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 12,
    paddingVertical: 14,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colores.borde,
  },
  filaElegida: {
    backgroundColor: colores.elegido,
  },
  marca: {
    color: colores.principal,
    fontSize: 16,
  },
  nombre: {
    flex: 1,
    fontSize: 16,
  },
});
