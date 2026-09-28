import { useHeaderHeight } from "expo-router/react-navigation";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  type ReactNode,
  type RefObject,
} from "react";
import {
  Keyboard,
  KeyboardAvoidingView,
  ScrollView,
  StyleSheet,
  TextInput,
  View,
  type TextInputProps,
} from "react-native";

import { colores } from "@/estilos";

/**
 * teclado.tsx — que el teclado no tape el campo en el que se escribe.
 *
 * Son tres piezas:
 *
 *  - `EvitarTeclado` le hace lugar al teclado. Con edge-to-edge (obligatorio en
 *    este SDK) Android ya no achica la ventana cuando sale el teclado, así que
 *    sin esto la parte de abajo de la pantalla queda debajo de él.
 *  - `useSeguirFoco` desplaza el `ScrollView` hasta el campo que tiene el foco.
 *    Hacerle lugar al teclado no alcanza si el campo está en el medio de una
 *    lista larga: el lugar queda abajo y el campo sigue donde estaba.
 *  - `CampoTexto` es el `TextInput` de la app. Además del estilo común, cubre
 *    el caso que `keyboardDidShow` no ve: pasar de un campo a otro con el
 *    teclado ya abierto.
 *
 * La solución que recomienda Expo es `react-native-keyboard-controller`, que
 * hace todo esto sola, pero no viene en Expo Go. Esto es el reemplazo hasta
 * que la app pase a un development build.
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
 * Lo que la pantalla le da a sus `CampoTexto` para que la llamen al recibir
 * el foco. `null` fuera de una pantalla que siga el foco: el campo funciona
 * igual, sólo que nadie lo lleva a la vista.
 */
const Contexto = createContext<(() => void) | null>(null);

/** Pone `llevarAlFoco` al alcance de los `CampoTexto` de adentro. */
export function SeguirFoco({
  llevarAlFoco,
  children,
}: {
  llevarAlFoco: () => void;
  children: ReactNode;
}) {
  return <Contexto.Provider value={llevarAlFoco}>{children}</Contexto.Provider>;
}

/** Mide el campo con foco dentro del contenido y desplaza hasta él. */
function llevar(
  scroll: RefObject<ScrollView | null>,
  contenido: RefObject<View | null>,
) {
  const campo = TextInput.State.currentlyFocusedInput();
  const dentro = contenido.current;
  if (!campo || !dentro) return;
  campo.measureLayout(
    dentro,
    (_x, y) => scroll.current?.scrollTo({ y: Math.max(0, y - MARGEN) }),
    () => {},
  );
}

/**
 * Los refs para el `ScrollView` y la función para sus campos:
 *
 *     const { scroll, contenido, llevarAlFoco } = useSeguirFoco();
 *     <ScrollView ref={scroll} innerViewRef={contenido}>
 *       <SeguirFoco llevarAlFoco={llevarAlFoco}>...</SeguirFoco>
 *     </ScrollView>
 *
 * (Sin `SeguirFoco` también anda, salvo al pasar de un campo a otro con el
 * teclado ya abierto.)
 *
 * Cuando aparece el teclado (o cuando un `CampoTexto` recibe el foco con el
 * teclado ya abierto), busca el campo con foco, mide dónde está dentro del
 * contenido del `ScrollView` y lo deja arriba de la pantalla: así lo que viene
 * debajo (los resultados de una búsqueda, el resto del formulario) queda a la
 * vista entre el campo y el teclado.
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
    const sub = Keyboard.addListener("keyboardDidShow", () =>
      llevar(scroll, contenido),
    );
    return () => sub.remove();
  }, []);

  // El cast es sólo de tipos: `innerViewRef` de `ScrollView` está declarado
  // como `RefObject<View>` sin `null`, y el `useRef(null)` de React 19 es
  // `RefObject<View | null>`. En runtime es el mismo objeto.
  return {
    scroll,
    contenido: contenido as RefObject<View>,
    llevarAlFoco: () => llevar(scroll, contenido),
  };
}

/**
 * El `TextInput` de la app: borde, tamaño de letra y seguir el foco.
 *
 * Si el teclado ya está abierto, `keyboardDidShow` no se vuelve a disparar al
 * tocar otro campo, así que es el campo el que avisa. Se espera un cuadro
 * (`requestAnimationFrame`) para que el foco ya esté registrado cuando la
 * pantalla pregunte cuál es el campo con foco.
 */
export function CampoTexto({ style, onFocus, ...props }: TextInputProps) {
  const llevarAlFoco = useContext(Contexto);
  return (
    <TextInput
      {...props}
      onFocus={(e) => {
        onFocus?.(e);
        if (llevarAlFoco && Keyboard.isVisible()) {
          requestAnimationFrame(llevarAlFoco);
        }
      }}
      placeholderTextColor={colores.ayuda}
      style={[styles.campo, style]}
    />
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  campo: {
    borderWidth: 1,
    borderColor: colores.borde,
    borderRadius: 6,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    backgroundColor: "white",
  },
});
