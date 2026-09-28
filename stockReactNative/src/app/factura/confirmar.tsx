import { router } from "expo-router";
import { Text, View } from "react-native";

import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";

/**
 * factura/confirmar.tsx — decidir cada renglón. Provisoria (etapa 2).
 *
 * Lo que importa de la navegación ya está acá: confirmar usa `replace` y no
 * `push`. `replace` saca esta pantalla del Stack y pone la de "confirmada" en
 * su lugar, así que ningún "atrás" puede volver a una confirmación que el
 * server ya escribió (y que un segundo intento rechazaría con 409).
 */
export default function Confirmar() {
  return (
    <View style={comunes.pantalla}>
      <Text style={comunes.ayuda}>
        Acá se va a decidir, renglón por renglón, a qué producto corresponde.
      </Text>
      <Boton
        titulo="Confirmar (simulado)"
        onPress={() => router.replace("/factura/confirmada")}
      />
    </View>
  );
}
