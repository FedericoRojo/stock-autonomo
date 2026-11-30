import * as ImagePicker from "expo-image-picker";

import type { HojaSubida } from "@/api";

/**
 * captura.ts — de dónde salen las fotos de las hojas.
 *
 * Es el ÚNICO archivo que sabe que hoy se usa `expo-image-picker`. El día que
 * se cambie por un escáner de documentos (que recorta, endereza y escanea
 * varias páginas seguidas), el cambio es acá adentro: por eso `capturarHojas`
 * devuelve una lista aunque el picker traiga una sola foto por vez.
 */

/** Una hoja lista para subir, más lo que la pantalla muestra de ella. */
export interface Hoja extends HojaSubida {
  /** El peso en bytes, si el sistema lo informa. */
  bytes: number | null;
}

export type Origen = "camara" | "galeria";

/**
 * Abre la cámara o la galería y devuelve las hojas elegidas, en orden.
 *
 * `[]` si el usuario canceló: cancelar no es un error. Tira un `Error` legible
 * si no hay permiso de cámara (la galería no lo pide en Android: usa el
 * selector del sistema).
 *
 * `quality: 1` y sin `allowsEditing`: la foto va tal cual la sacó el teléfono.
 * Comprimir o recortar acá cambiaría lo que lee el modelo, y eso se decide
 * midiendo, no de paso.
 *
 * Una por vez (`allowsMultipleSelection: false`), igual que en la web: la
 * galería de Android no garantiza devolver una multi-selección en el orden en
 * que se tocó, y el orden de las hojas es un dato.
 */
export async function capturarHojas(origen: Origen): Promise<Hoja[]> {
  const opciones: ImagePicker.ImagePickerOptions = {
    mediaTypes: ["images"],
    quality: 1,
    allowsEditing: false,
    allowsMultipleSelection: false,
  };

  let resultado: ImagePicker.ImagePickerResult;
  if (origen === "camara") {
    const permiso = await ImagePicker.requestCameraPermissionsAsync();
    if (!permiso.granted) {
      throw new Error(
        "no hay permiso para usar la cámara. Se habilita en los ajustes del " +
          "teléfono, en los permisos de Expo Go.",
      );
    }
    resultado = await ImagePicker.launchCameraAsync(opciones);
  } else {
    resultado = await ImagePicker.launchImageLibraryAsync(opciones);
  }

  if (resultado.canceled) return [];
  return resultado.assets.map(aHoja);
}

/**
 * Del asset del picker a una hoja con nombre y tipo confiables.
 *
 * El nombre no es cosmético: el server guarda la hoja con la extensión del
 * nombre (`_extension` en `stock/app/facturas/subidas.py`) y de esa extensión sale el
 * tipo de imagen que le llega al modelo. La cámara puede devolver `fileName`
 * vacío, así que en ese caso el nombre se arma con la extensión que
 * corresponde al `mimeType`.
 */
function aHoja(asset: ImagePicker.ImagePickerAsset): Hoja {
  const tipo = asset.mimeType ?? tipoPorExtension(asset.uri) ?? "image/jpeg";
  const nombre = asset.fileName || `hoja-${Date.now()}.${extensionPorTipo(tipo)}`;
  return {
    uri: asset.uri,
    nombre,
    tipo,
    bytes: asset.fileSize ?? null,
  };
}

const EXTENSIONES: Record<string, string> = {
  "image/jpeg": "jpg",
  "image/png": "png",
  "image/webp": "webp",
  "image/heic": "heic",
};

function extensionPorTipo(tipo: string): string {
  return EXTENSIONES[tipo] ?? "jpg";
}

function tipoPorExtension(uri: string): string | null {
  const ext = uri.split(".").pop()?.toLowerCase();
  if (ext === "jpg") return "image/jpeg";
  const tipo = Object.keys(EXTENSIONES).find((t) => EXTENSIONES[t] === ext);
  return tipo ?? null;
}
