import { useHeaderHeight } from "expo-router/react-navigation";
import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import {
  Keyboard,
  KeyboardAvoidingView,
  ScrollView,
  StyleSheet,
  TextInput,
  View,
} from "react-native";

/**
 * teclado.tsx — que el teclado no tape el campo en el que se escribe.
 *
 * Son dos piezas que van juntas, porque hacen falta las dos:
 *
 *  - `EvitarTeclado` le hace lugar al teclado. Con edge-to-edge (obligatorio en
 *    este SDK) Android ya no achica la ventana cuando sale el teclado, así que
 *    sin esto la parte de abajo de la pantalla queda debajo de él.
 *  - `useSeguirFoco` desplaza el `ScrollView` hasta el campo que tiene el foco.
 *    Hacerle lugar al teclado no alcanza si el campo está en el medio de una
 *    lista larga: el lugar queda abajo y el campo sigue donde estaba.
 *
 * La solución que recomienda Expo es `react-native-keyboard-controller`, que
 * hace las dos cosas sola, pero no viene en Expo Go. Esto es el reemplazo
 * hasta que la app pase a un development build.
 */

/**
 * Envuelve la pantalla entera (el `ScrollView` y, si hay, la `BarraInferior`).
 *
 * El offset es la barra de arriba: el `KeyboardAvoidingView` calcula con su
 * posición relativa a su contenedor, no a la pantalla, y sin él se queda
 * corto justo esa altura.
 */
export function EvitarTeclado({ children }: { children: ReactNode }) {
  const alturaBarra = useHeaderHeight();
  return (
    <KeyboardAvoidingView
      behavior="padding"
      keyboardVerticalOffset={alturaBarra}
      style={styles.flex}
    >
      {children}
    </KeyboardAvoidingView>
  );
}

/** Cuánto aire dejar arriba del campo al desplazarse hasta él. */
const MARGEN = 16;

/**
 * Los dos refs que hay que pasarle al `ScrollView`:
 *
 *     const { scroll, contenido } = useSeguirFoco();
 *     <ScrollView ref={scroll} innerViewRef={contenido}>
 *
 * Cuando aparece el teclado, busca el campo con foco, mide dónde está dentro
 * del contenido del `ScrollView` y lo deja arriba de la pantalla: así lo que
 * viene debajo (los resultados de una búsqueda, el resto del formulario)
 * queda a la vista entre el campo y el teclado.
 *
 * Se espera a `keyboardDidShow` y no al foco porque recién ahí el
 * `EvitarTeclado` achicó el área. Si el campo con foco no está en este
 * `ScrollView` (las pantallas de atrás del Stack siguen montadas y también
 * escuchan), la medición falla y no se hace nada.
 */
export function useSeguirFoco() {
  const scroll = useRef<ScrollView>(null);
  const contenido = useRef<View>(null);

  useEffect(() => {
    const sub = Keyboard.addListener("keyboardDidShow", () => {
      const campo = TextInput.State.currentlyFocusedInput();
      const dentro = contenido.current;
      if (!campo || !dentro) return;
      campo.measureLayout(
        dentro,
        (_x, y) => scroll.current?.scrollTo({ y: Math.max(0, y - MARGEN) }),
        () => {},
      );
    });
    return () => sub.remove();
  }, []);

  // El cast es sólo de tipos: `innerViewRef` de `ScrollView` está declarado
  // como `RefObject<View>` sin `null`, y el `useRef(null)` de React 19 es
  // `RefObject<View | null>`. En runtime es el mismo objeto.
  return { scroll, contenido: contenido as RefObject<View> };
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
});
