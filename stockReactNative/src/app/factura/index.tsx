import { router } from "expo-router";
import { useHeaderHeight } from "expo-router/react-navigation";
import { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Keyboard,
  KeyboardAvoidingView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { listarProveedores, subirFactura, urlServer, verFactura } from "@/api";
import { Boton } from "@/componentes/Boton";
import { colores, comunes } from "@/estilos";
import { Bloqueo } from "@/factura/Bloqueo";
import { useFactura } from "@/factura/contexto";
import { ListaHojas } from "@/factura/ListaHojas";
import { SelectorProveedor } from "@/factura/SelectorProveedor";
import type { Proveedor } from "@/tipos";

/**
 * factura/index.tsx — el primer paso: proveedor, hojas, procesar.
 *
 *     elegir proveedor → hojas en orden → POST /facturas → resultado
 *
 * La lista de proveedores y el "procesando" son de esta pantalla; lo que es de
 * la factura (proveedor elegido, hojas, resultado) va al Context, porque las
 * pantallas que siguen lo leen de ahí.
 */
export default function NuevaFactura() {
  const { proveedor, setProveedor, hojas, setHojas, setResultado } = useFactura();

  const [proveedores, setProveedores] = useState<Proveedor[] | null>(null);
  const [errorProveedores, setErrorProveedores] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);
  /** Sube con cada "Reintentar"; el efecto depende de él y vuelve a pedir. */
  const [intento, setIntento] = useState(0);

  const [procesando, setProcesando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [idBuscado, setIdBuscado] = useState("");

  const alturaBarra = useHeaderHeight();
  // Con edge-to-edge el contenido llega hasta el borde físico, por debajo de
  // la barra de navegación de Android: sin este margen, el final de la página
  // queda escondido y el scroll no llega a mostrarlo.
  const bordes = useSafeAreaInsets();
  const scroll = useRef<ScrollView>(null);
  const campoId = useRef<TextInput>(null);

  // El campo del atajo es lo último de la pantalla, así que cuando el teclado
  // aparece por él, alcanza con bajar hasta el final. Se espera a
  // `keyboardDidShow` y no al foco porque recién ahí el `KeyboardAvoidingView`
  // achicó el área y hay lugar a dónde bajar.
  useEffect(() => {
    const sub = Keyboard.addListener("keyboardDidShow", () => {
      if (campoId.current?.isFocused()) scroll.current?.scrollToEnd();
    });
    return () => sub.remove();
  }, []);

  // El estado sólo cambia en los callbacks de la promesa, nunca en el cuerpo
  // del efecto: así lo pide el lint del React Compiler. `vigente` descarta la
  // respuesta de un pedido viejo si llega después de uno nuevo.
  useEffect(() => {
    let vigente = true;
    listarProveedores()
      .then((ps) => {
        if (!vigente) return;
        setProveedores(ps);
        setErrorProveedores(null);
      })
      .catch((e: Error) => {
        // Un server caído o una IP equivocada no dan un 500 sino un
        // "Network request failed" pelado, que es el "Failed to fetch" del
        // browser: por eso se muestra a qué server se intentó llegar.
        if (vigente) setErrorProveedores(e.message);
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [intento]);

  function reintentar() {
    setCargando(true);
    setIntento((i) => i + 1);
  }

  async function procesar() {
    if (proveedor === null || hojas.length === 0) return;
    setError(null);
    setProcesando(true);
    try {
      setResultado(await subirFactura(proveedor.id, hojas));
      router.push("/factura/resultado");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProcesando(false);
    }
  }

  /** El atajo: una factura ya procesada, sin llamar al modelo ni gastar cuota. */
  async function abrirExistente() {
    const id = idBuscado.trim();
    if (!id) return;
    setError(null);
    try {
      setResultado(await verFactura(id));
      router.push("/factura/resultado");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const listo = proveedor !== null && hojas.length > 0;

  // `behavior="padding"` también en Android: con edge-to-edge (obligatorio en
  // este SDK) Android ya no achica la ventana cuando sale el teclado, así que
  // alguien tiene que hacerle lugar. El offset es la barra de arriba: el
  // `KeyboardAvoidingView` calcula con su posición relativa a su contenedor,
  // no a la pantalla, y sin él se queda corto justo esa altura.
  return (
    <KeyboardAvoidingView
      behavior="padding"
      keyboardVerticalOffset={alturaBarra}
      style={styles.flex}
    >
      <ScrollView
        ref={scroll}
        contentContainerStyle={[
          comunes.pantallaScroll,
          { paddingBottom: 16 + bordes.bottom },
        ]}
        keyboardShouldPersistTaps="handled"
      >
        {error && <Text style={comunes.error}>{error}</Text>}

        <Text style={comunes.titulo}>1 · Proveedor</Text>
        {cargando ? (
          <ActivityIndicator size="large" />
        ) : errorProveedores ? (
          <View style={styles.bloque}>
            <Text style={comunes.error}>
              No se pudieron traer los proveedores: {errorProveedores}
            </Text>
            <Text style={comunes.ayuda}>
              Server: {servidorVisible()}. ¿Está levantado uvicorn con --host
              0.0.0.0 y abierto el puerto en el firewall?
            </Text>
            <Boton titulo="Reintentar" secundario onPress={reintentar} />
          </View>
        ) : (
          <SelectorProveedor
            proveedores={proveedores ?? []}
            elegido={proveedor?.id ?? null}
            onElegir={setProveedor}
          />
        )}

        <Text style={comunes.titulo}>2 · Hojas</Text>
        <ListaHojas hojas={hojas} onCambiar={setHojas} />

        <View style={styles.bloque}>
          <Boton titulo="Procesar factura" deshabilitado={!listo} onPress={procesar} />
          <Text style={comunes.ayuda}>
            {listo
              ? "Va a tardar varios minutos: una llamada al modelo por hoja."
              : "Hace falta un proveedor y al menos una hoja."}
          </Text>
        </View>

        {/* `__DEV__` es true mientras la app corre desde `npx expo start`: el
            atajo no existiría en una versión instalada de verdad. */}
        {__DEV__ && (
          <View style={[styles.bloque, styles.atajo]}>
            <Text style={comunes.titulo}>Atajo de desarrollo</Text>
            <Text style={comunes.ayuda}>
              Abrir una factura ya procesada por su id, sin llamar al modelo.
              Sirve para iterar las pantallas siguientes sin gastar cuota.
            </Text>
            <TextInput
              ref={campoId}
              value={idBuscado}
              onChangeText={setIdBuscado}
              onSubmitEditing={abrirExistente}
              placeholder="20260922-113232-05079b"
              autoCapitalize="none"
              autoCorrect={false}
              returnKeyType="go"
              style={styles.campo}
            />
            <Boton
              titulo="Abrir"
              secundario
              deshabilitado={idBuscado.trim() === ""}
              onPress={abrirExistente}
            />
          </View>
        )}

        {procesando && <Bloqueo hojas={hojas.length} />}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

/** La URL del server, o el motivo por el que no hay una. */
function servidorVisible(): string {
  try {
    return urlServer();
  } catch {
    return "(sin configurar)";
  }
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  bloque: {
    gap: 8,
  },
  atajo: {
    marginTop: 16,
    paddingTop: 16,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colores.borde,
  },
  campo: {
    borderWidth: 1,
    borderColor: colores.borde,
    borderRadius: 6,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
  },
});
