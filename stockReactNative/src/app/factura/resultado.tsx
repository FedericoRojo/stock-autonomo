import { router } from "expo-router";
import { ScrollView, StyleSheet, Text } from "react-native";

import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";

/**
 * factura/resultado.tsx — lo que extrajo el modelo. Provisoria (etapa 3).
 *
 * Por ahora muestra lo mínimo para verificar la subida: el `id` (seleccionable,
 * para anotarlo y usar el atajo), cuántos renglones vinieron y los avisos. En
 * la etapa 4 muestra los renglones.
 */
export default function Resultado() {
  const { resultado } = useFactura();

  if (!resultado) {
    return (
      <ScrollView contentContainerStyle={comunes.pantalla}>
        <Text style={comunes.ayuda}>No hay ninguna factura abierta.</Text>
      </ScrollView>
    );
  }

  return (
    <ScrollView contentContainerStyle={comunes.pantalla}>
      <Text style={comunes.titulo}>{resultado.proveedor.nombre}</Text>
      <Text selectable style={styles.id}>
        {resultado.id}
      </Text>
      <Text>
        {resultado.hojas} {resultado.hojas === 1 ? "hoja" : "hojas"} ·{" "}
        {resultado.doc.items.length} renglones · {resultado.estado}
      </Text>
      {resultado.avisos.map((aviso, i) => (
        <Text key={i} style={comunes.error}>
          {aviso}
        </Text>
      ))}
      <Text style={comunes.ayuda}>Acá van a ir los renglones extraídos.</Text>
      <Boton
        titulo="Confirmar renglones →"
        onPress={() => router.push("/factura/confirmar")}
      />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  id: {
    fontFamily: "monospace",
    fontSize: 16,
  },
});
