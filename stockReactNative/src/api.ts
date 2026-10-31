/**
 * api.ts — las llamadas al server de `stock/`.
 *
 * Es el `api.ts` de `stockFrontend` con dos cambios, los dos por estar en un
 * teléfono y no en un browser:
 *
 *  - La URL del server no puede ser `localhost`: en el teléfono, `localhost` es
 *    el teléfono. Tiene que ser la IP de la PC en el wifi, que se saca de
 *    dónde vino el bundle (ver `urlServer`).
 *  - Una hoja no es un `File` sino una `uri` a una imagen guardada en el
 *    teléfono (ver `HojaSubida`).
 *
 * El resto sigue igual: son `fetch` pelados y un helper que convierte el
 * `{"detail": ...}` de FastAPI en un `Error` con texto legible. El `detail` es
 * lo único que el server manda cuando algo sale mal, y es bueno —"no hay ningún
 * proveedor con id 7", "falló la llamada al modelo (...)"—, así que tirarlo y
 * mostrar "error 400" sería perder la única explicación que hay.
 */

import Constants from "expo-constants";
import { File } from "expo-file-system";

import type {
  Candidato,
  CandidatosFactura,
  Proveedor,
  RenglonConfirmado,
  RespuestaChat,
  RespuestaFactura,
  ResumenConfirmacion,
} from "./tipos";

/** Donde escucha uvicorn en la PC. */
const PUERTO_SERVER = 8000;

/**
 * De dónde leer el server: la misma PC que sirve el bundle, en `PUERTO_SERVER`.
 *
 * El teléfono ya sabe llegar a la PC: es de donde bajó la app. Expo deja esa
 * dirección en `hostUri` (`"192.168.0.206:8081"`, la del QR), así que alcanza
 * con cambiarle el puerto, y la IP deja de ser algo que configurar al cambiar
 * de wifi. Con cable (`npx expo start --localhost` y `adb reverse` de los dos
 * puertos) `hostUri` es `localhost`, y también sirve: `adb reverse` hace que
 * el `localhost` del teléfono sea la PC.
 *
 * `EXPO_PUBLIC_API_URL`, de `.env.local`, gana si está: para un server que no
 * corre en la PC de Expo. Expo reemplaza `process.env.EXPO_PUBLIC_...` por su
 * valor al armar el bundle, y sólo reconoce esa forma exacta: ni
 * `process.env["..."]` ni desestructurar. Cambiar el `.env.local` pide un
 * reload completo de la app, no reiniciar Expo.
 *
 * Sin `hostUri` (una build de producción) no hay de dónde sacarla, y es mejor
 * fallar diciéndolo que con un "Network request failed" que no dice que el
 * problema es la configuración.
 */
export function urlServer(): string {
  const url = process.env.EXPO_PUBLIC_API_URL;
  if (url) return url.replace(/\/+$/, "");

  const host = Constants.expoConfig?.hostUri?.split(":")[0];
  if (!host) {
    throw new Error(
      "No sé dónde está el server: la app no vino de Expo. Poné " +
        "EXPO_PUBLIC_API_URL en .env.local (ver .env.example).",
    );
  }
  return `http://${host}:${PUERTO_SERVER}`;
}

/** La respuesta, o un `Error` con el `detail` que mandó el server. */
async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    // El body de un 4xx/5xx de FastAPI es `{"detail": ...}`, pero un 502 de un
    // proxy o un server caído no, así que el texto crudo es el plan B.
    const texto = await res.text();
    let detalle = texto;
    try {
      const cuerpo = JSON.parse(texto);
      if (typeof cuerpo?.detail === "string") detalle = cuerpo.detail;
    } catch {
      /* no era JSON; queda el texto crudo */
    }
    throw new Error(`${res.status} — ${detalle}`);
  }
  return res.json() as Promise<T>;
}

/** Los proveedores cargados. No hay forma de crear uno desde acá. */
export async function listarProveedores(): Promise<Proveedor[]> {
  return json<Proveedor[]>(await fetch(`${urlServer()}/proveedores`));
}

/**
 * Lo que `subirFactura` necesita de una hoja.
 *
 * No es un `File` del browser: es la `uri` de la imagen en el teléfono, y el
 * nombre y el tipo MIME con que va a llegar al server. Es lo que va a producir la captura (picker hoy, escáner
 * mañana), y es lo único que esta capa sabe de ella.
 */
export interface HojaSubida {
  uri: string;
  nombre: string;
  tipo: string;
}

/**
 * Las hojas de una factura → lo que extrajo el modelo. Tarda varios minutos.
 *
 * El orden de `hojas` es el orden de las hojas: se hace un `append` por hoja
 * sobre la misma clave `imagenes`, y ese es el orden en que FastAPI arma su
 * `list[UploadFile]`. Es lo que después decide, en la fusión, cuál recuadro de
 * totales manda.
 *
 * El `Content-Type` NO se setea a mano: lo arma el `fetch` de Expo con el `boundary`
 * del multipart, igual que el browser, y escribirlo rompe el parseo del otro
 * lado.
 *
 * Tampoco hay `AbortController`. La espera larga es el comportamiento esperado
 * —una llamada al modelo por hoja, sincrónica— y un timeout sólo lograría
 * tirar a la basura una extracción que el server igual va a terminar.
 */
export async function subirFactura(
  proveedorId: number,
  hojas: HojaSubida[],
): Promise<RespuestaFactura> {
  const form = new FormData();
  form.append("proveedor_id", String(proveedorId));
  for (const hoja of hojas) {
    // No va el `{ uri, name, type }` clásico de React Native: desde el SDK 52
    // el `fetch` global es el de Expo (`expo/fetch`), que no lo entiende y
    // falla con "Unsupported FormDataPart implementation". Lo que sí acepta es
    // cualquier objeto con `bytes()`, y de ese objeto toma `name` y `type` para
    // la parte del multipart. El `File` de expo-file-system tiene `bytes()`,
    // pero su `name` es el de la uri y no se puede cambiar, y el nombre importa
    // (ver `aHoja` en `factura/captura.ts`): por eso se lo envuelve.
    // El cast es sólo para TypeScript, que tipa `FormData` con la versión del
    // browser (string | Blob).
    const archivo = new File(hoja.uri);
    const parte = {
      name: hoja.nombre,
      type: hoja.tipo,
      bytes: () => archivo.bytes(),
    };
    form.append("imagenes", parte as unknown as Blob);
  }

  return json<RespuestaFactura>(
    await fetch(`${urlServer()}/facturas`, { method: "POST", body: form }),
  );
}

/**
 * Una factura ya procesada, sin llamar al modelo.
 *
 * Es el atajo para desarrollar: se sube una factura real una vez, se anota el
 * `id`, y la pantalla de resultado se itera contra ella gratis y con el mismo
 * dato siempre. Volver a subir la misma foto no es gratis: otro id, otra
 * llamada paga, otros cinco minutos.
 */
export async function verFactura(id: string): Promise<RespuestaFactura> {
  return json<RespuestaFactura>(
    await fetch(`${urlServer()}/facturas/${encodeURIComponent(id)}`),
  );
}

/**
 * Para cada renglón, los productos que pueden ser, en orden.
 *
 * No escribe nada —ni siquiera el log, que lo escribe `confirmar` corriendo la
 * misma búsqueda de nuevo—, así que se puede pedir tantas veces como haga
 * falta: recargar la pantalla no deja rastro ni ensucia la medición.
 */
export async function candidatosFactura(
  id: string,
  k = 5,
): Promise<CandidatosFactura> {
  return json<CandidatosFactura>(
    await fetch(
      `${urlServer()}/facturas/${encodeURIComponent(id)}/candidatos?k=${k}`,
    ),
  );
}

/** Búsqueda manual en el catálogo, para cuando ningún candidato sirve. */
export async function buscarProductos(q: string, k = 10): Promise<Candidato[]> {
  return json<Candidato[]>(
    await fetch(`${urlServer()}/productos?q=${encodeURIComponent(q)}&k=${k}`),
  );
}

/**
 * El usuario decidió cada renglón. Se escribe todo o nada.
 *
 * `renglones` tiene que cubrir TODAS las filas de `doc.items`, una vez cada
 * una: una factura confirmada a medias no es un estado que exista. Los
 * renglones que la pantalla agrupó se expanden acá, una entrada por fila.
 *
 * Escribe de verdad: crea productos, suma stock y graba aliases. No hay cómo
 * deshacerlo, y un segundo intento sobre la misma factura es 409.
 */
export async function confirmarFactura(
  id: string,
  renglones: RenglonConfirmado[],
): Promise<ResumenConfirmacion> {
  return json<ResumenConfirmacion>(
    await fetch(`${urlServer()}/facturas/${encodeURIComponent(id)}/confirmar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ renglones }),
    }),
  );
}

/**
 * Un mensaje al chat de β → su respuesta. Tarda unos segundos (el LLM).
 *
 * Hay un solo chat en el server y la conversación es lineal: un 409 quiere
 * decir que todavía no llegó la respuesta del mensaje anterior. La pantalla no
 * deja mandar otro mientras espera, así que en la práctica no pasa.
 */
export async function mandarMensaje(texto: string): Promise<RespuestaChat> {
  return json<RespuestaChat>(
    await fetch(`${urlServer()}/chat/mensaje`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texto }),
    }),
  );
}

/**
 * Cierra la conversación en el server y la próxima empieza de cero. No borra
 * nada de la base: la conversación queda en el registro para medir.
 *
 * Contesta 204, sin cuerpo, así que no pasa por `json` salvo para el error.
 */
export async function resetearChat(): Promise<void> {
  const res = await fetch(`${urlServer()}/chat/reset`, { method: "POST" });
  if (!res.ok) await json<never>(res);
}
