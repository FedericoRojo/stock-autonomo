import { Stack } from "expo-router";
import { useRef, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { mandarMensaje, resetearChat } from "@/api";
import { Burbuja, type Mensaje } from "@/chat/Burbuja";
import { Boton } from "@/componentes/Boton";
import { CampoTexto, EvitarTeclado } from "@/componentes/teclado";
import { colores, comunes } from "@/estilos";

/**
 * chat.tsx — el chat con β (etapa 6 de la búsqueda conversacional).
 *
 * Un solo chat, mínimo, para ver a β andando: se escribe como en WhatsApp y β
 * contesta, pregunta o lista. Las listas se contestan escribiendo ("la 2", "la
 * verde pastel"), igual que en los guiones con que se midió.
 *
 * La conversación vive en el server, no acá: esta pantalla sólo muestra las
 * burbujas. Es lineal —un mensaje, su respuesta, el siguiente—, así que
 * mientras β piensa no se puede mandar otro ni resetear.
 *
 * "Resetear" cierra la conversación en el server y borra las burbujas; la
 * conversación queda en la base para medir. Salir con "atrás" borra sólo las
 * burbujas: al volver, la conversación del server sigue donde estaba.
 */
export default function Chat() {
  const [mensajes, setMensajes] = useState<Mensaje[]>([]);
  const [texto, setTexto] = useState("");
  const [esperando, setEsperando] = useState(false);
  const lista = useRef<FlatList<Mensaje>>(null);
  const bordes = useSafeAreaInsets();

  const agregar = (m: Mensaje) => setMensajes((anteriores) => [...anteriores, m]);

  async function enviar() {
    const limpio = texto.trim();
    if (!limpio || esperando) return;
    setTexto("");
    agregar({ tipo: "cliente", texto: limpio });
    setEsperando(true);
    try {
      const r = await mandarMensaje(limpio);
      agregar({ tipo: "sistema", texto: r.texto, latencia_s: r.latencia_s });
    } catch (e) {
      agregar({ tipo: "error", texto: (e as Error).message });
    } finally {
      setEsperando(false);
    }
  }

  async function resetear() {
    if (esperando) return;
    setEsperando(true);
    try {
      await resetearChat();
      setMensajes([]);
    } catch (e) {
      agregar({ tipo: "error", texto: (e as Error).message });
    } finally {
      setEsperando(false);
    }
  }

  return (
    <EvitarTeclado>
      <Stack.Screen
        options={{
          headerRight: () => (
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ disabled: esperando }}
              disabled={esperando}
              onPress={resetear}
              hitSlop={8}
            >
              <Text style={[styles.resetear, esperando && styles.resetearOff]}>
                Resetear
              </Text>
            </Pressable>
          ),
        }}
      />
      <FlatList
        ref={lista}
        data={mensajes}
        keyExtractor={(_, i) => String(i)}
        renderItem={({ item }) => <Burbuja mensaje={item} />}
        contentContainerStyle={styles.lista}
        // Al llegar una burbuja nueva (o al achicarse por el teclado), al final.
        onContentSizeChange={() => lista.current?.scrollToEnd({ animated: true })}
        onLayout={() => lista.current?.scrollToEnd({ animated: false })}
        ListEmptyComponent={
          <Text style={comunes.ayuda}>
            Escribí qué estás buscando, como en WhatsApp.
          </Text>
        }
        ListFooterComponent={
          esperando ? <Text style={styles.escribiendo}>escribiendo…</Text> : null
        }
        keyboardShouldPersistTaps="handled"
      />
      <View style={[styles.barra, { paddingBottom: 12 + bordes.bottom }]}>
        <CampoTexto
          value={texto}
          onChangeText={setTexto}
          placeholder="Escribí tu mensaje…"
          onSubmitEditing={enviar}
          returnKeyType="send"
          submitBehavior="submit"
          maxLength={1000}
          style={styles.campo}
        />
        <Boton
          titulo="Enviar"
          onPress={enviar}
          deshabilitado={esperando || !texto.trim()}
        />
      </View>
    </EvitarTeclado>
  );
}

const styles = StyleSheet.create({
  lista: {
    flexGrow: 1,
    padding: 16,
    gap: 8,
  },
  escribiendo: {
    color: colores.ayuda,
    fontStyle: "italic",
  },
  barra: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 16,
    paddingTop: 12,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colores.borde,
    backgroundColor: "white",
  },
  campo: {
    flex: 1,
  },
  resetear: {
    color: colores.principal,
    fontWeight: "bold",
    fontSize: 16,
  },
  resetearOff: {
    color: colores.deshabilitado,
  },
});
