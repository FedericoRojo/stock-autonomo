import { useState } from "react";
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
 * Es desplegable: cerrada muestra sólo el elegido; al tocarla se abre la lista,
 * y elegir uno la vuelve a cerrar. Se despliega en el lugar, empujando lo de
 * abajo, y no como un modal: la pantalla ya es un `ScrollView` y así no hay que
 * manejar un overlay aparte.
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
  const [abierta, setAbierta] = useState(false);

  if (proveedores.length === 0) {
    return <Text style={comunes.ayuda}>No hay proveedores cargados en la base.</Text>;
  }

  const proveedorElegido = proveedores.find((p) => p.id === elegido);

  function elegir(p: Proveedor) {
    onElegir(p);
    setAbierta(false);
  }

  return (
    <View style={styles.lista}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: abierta, disabled: deshabilitado }}
        disabled={deshabilitado}
        onPress={() => setAbierta(!abierta)}
        style={styles.cabecera}
      >
        {proveedorElegido ? (
          <>
            <Text style={styles.nombre}>{proveedorElegido.nombre}</Text>
            <Text style={comunes.ayuda}>{proveedorElegido.clave}</Text>
          </>
        ) : (
          <Text style={[styles.nombre, comunes.ayuda]}>Elegí un proveedor</Text>
        )}
        <Text style={styles.marca}>{abierta ? "▴" : "▾"}</Text>
      </Pressable>

      {abierta && (
        <View accessibilityRole="radiogroup">
          {proveedores.map((p) => {
            const esElegido = p.id === elegido;
            return (
              <Pressable
                key={p.id}
                accessibilityRole="radio"
                accessibilityState={{ checked: esElegido, disabled: deshabilitado }}
                disabled={deshabilitado}
                onPress={() => elegir(p)}
                style={[styles.fila, esElegido && styles.filaElegida]}
              >
                <Text style={styles.nombre}>{p.nombre}</Text>
                <Text style={comunes.ayuda}>{p.clave}</Text>
              </Pressable>
            );
          })}
        </View>
      )}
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
  cabecera: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 12,
    paddingVertical: 14,
  },
  fila: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 12,
    paddingVertical: 14,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colores.borde,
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
