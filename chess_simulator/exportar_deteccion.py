"""Detección de la cámara → JSON para brazo_kinova.control.ciclo. No abre cámaras ni ventanas.

Dos cámaras (ExportadorPosicion): guarda la posición confirmada que muestra
el tablero, {"piezas": [{"tipo", "color", "casilla"}], "dudosas": [...]}.
El brazo va al centro de cada casilla (brazo_kinova.control.conversion).

Una cámara (ExportadorDeteccion): lista de {"tipo", "color", "casilla", "x_m", "y_m"}; tipo T/C/A/D/R/P,
color BLANCA/NEGRA/DUDOSA, (x_m, y_m) en metros desde a8 con TableroFisico.a_metros
sobre el punto de apoyo de apoyo_tablero (nunca el centro de la casilla).

Solo se guarda un cuadro que Quietud dio por estable, el mismo que analizó YOLO.
Si alguna pieza del cuadro no se puede guardar, no se guarda el cuadro: una
pieza omitida dejaría su casilla aparentemente libre para el brazo.
"""
import json
import os
from pathlib import Path
import tempfile

from chess_simulator.captura_estable import Quietud, tablero_enderezado
from chess_simulator.seguimiento import indices, nombre
from chess_simulator.vision_vivo import apoyo_tablero, homografia, separar_razon


def traducir(codigo):
    """'C' → ('C', 'BLANCA'), 'c' → ('C', 'NEGRA'), '?C' → ('C', 'DUDOSA')."""
    if codigo.startswith("?"):
        return codigo[1:].upper(), "DUDOSA"
    return codigo.upper(), "BLANCA" if codigo.isupper() else "NEGRA"


def casilla_en_metros(x_m, y_m, tablero):
    """Casilla que contiene el punto, con la misma regla que brazo_kinova.control.conversion."""
    if not (0 <= x_m <= tablero.ancho_m and 0 <= y_m <= tablero.alto_m):
        return None
    columna = min(7, int(x_m / (tablero.ancho_m / 8)))
    fila = min(7, int(y_m / (tablero.alto_m / 8)))
    return nombre(fila, columna)


def piezas_para_brazo(obs, apoyos, razones, detecciones, esquinas, tablero):
    """Devuelve (piezas, avisos). Con algún aviso, piezas es None: no se guarda el cuadro."""
    candidatas, avisos = [], []
    for (fila, col), (x, y, _) in apoyos.items():
        tipo, color = traducir(obs.tablero[fila][col])
        candidatas.append((nombre(fila, col), tipo, color, x, y))
    matriz = homografia(esquinas)
    for razon in razones:
        causas, casilla = separar_razon(razon)
        if causas != ["Color dudoso"]:
            avisos.append(f"{razon}: no se sabe qué hay en esa casilla")
            continue
        # Solo el color falla: confianza suficiente y sin conflicto. Se toma la
        # misma detección que eligió construir_observacion (la de más confianza).
        fila, col = indices(casilla)
        propias = [(d, apoyo_tablero(d, matriz)) for d in detecciones]
        propias = [(d, p) for d, p in propias if 0 <= p[0] < 8 and 0 <= p[1] < 8
                   and (int(p[1]), int(p[0])) == (fila, col)]
        if not propias:
            avisos.append(f"Sin detección para la pieza dudosa en {casilla}")
            continue
        d, (x, y) = max(propias, key=lambda v: v[0]["conf"])
        candidatas.append((casilla, d["pieza"].upper(), "DUDOSA", x, y))
    piezas = []
    for casilla, tipo, color, x, y in sorted(candidatas):
        x_m, y_m = tablero.a_metros(x, y)
        real = casilla_en_metros(x_m, y_m, tablero)
        if real != casilla:
            avisos.append(f"{tipo} {color} en {casilla}: el apoyo ({x_m:.4f}, {y_m:.4f}) m cae en "
                          f"{real or 'fuera del tablero'}; no se usa el centro como respaldo")
            continue
        piezas.append({"tipo": tipo, "color": color, "casilla": casilla, "x_m": x_m, "y_m": y_m})
    return (None if avisos else piezas), avisos


def guardar_atomico(ruta, piezas):
    """Escribe en un temporal de la misma carpeta y lo renombra: nunca queda a medias."""
    ruta = Path(ruta)
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
            json.dump(piezas, archivo, ensure_ascii=False, indent=2, allow_nan=False)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, ruta)
    except BaseException:
        try:
            os.unlink(temporal)
        except FileNotFoundError:
            pass
        raise


class ExportadorDeteccion:
    """Guarda una vez por cada periodo quieto; vuelve a guardar tras un movimiento."""

    def __init__(self, ruta, tablero, umbral=4.0, frames_minimos=5):
        self.ruta, self.tablero = Path(ruta), tablero
        self.quietud = Quietud(umbral, frames_minimos)
        self.esquinas = None
        self.guardado = False

    def procesar(self, salida, esquinas, obs, apoyos, razones):
        """Devuelve (guardado, mensaje); mensaje es None si no hay nada que informar."""
        if self.esquinas != [tuple(p) for p in esquinas]:
            # Recalibrar cambia la vista del tablero: la quietud empieza de cero.
            self.esquinas = [tuple(p) for p in esquinas]
            self.quietud.reiniciar()
            self.guardado = False
        estable = self.quietud.agregar(tablero_enderezado(salida["frame"], esquinas), salida["secuencia"])
        if self.quietud.racha == 0:
            self.guardado = False
        if not estable or self.guardado:
            return False, None
        if not (self.quietud.secuencia == salida["secuencia"] == obs.secuencia):
            return False, "Detección no guardada: el cuadro estable no es el que analizó YOLO"
        piezas, avisos = piezas_para_brazo(obs, apoyos, razones, salida["detecciones"], esquinas, self.tablero)
        if piezas is None:
            return False, "Detección no guardada: " + "; ".join(avisos)
        guardar_atomico(self.ruta, piezas)
        self.guardado = True
        return True, f"Detección guardada en {self.ruta}: {len(piezas)} piezas (cuadro {salida['secuencia']})"


def deteccion_de_posicion(posicion, dudosas, secuencia):
    """Posición confirmada del seguimiento → objeto JSON para brazo_kinova.control.ciclo."""
    piezas = [{"tipo": tipo, "color": color, "casilla": nombre(f, c)}
              for f in range(8) for c in range(8) if posicion[f][c]
              for tipo, color in [traducir(posicion[f][c])]]
    return {"fuente": "dos_camaras", "secuencia": secuencia,
            "piezas": sorted(piezas, key=lambda p: p["casilla"]),
            "dudosas": sorted(nombre(f, c) for f, c in dudosas)}


class ExportadorPosicion:
    """Guarda la posición del tablero de dos cámaras cuando cambia y está confirmada.

    Espera a que el seguimiento no tenga cambios pendientes de confirmar: la
    "foto" se toma con la escena quieta. Las casillas dudosas se guardan para
    que el brazo se niegue a usarlas.
    """

    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.ultima = None

    def procesar(self, seguimiento, secuencia):
        """Devuelve un mensaje si cambiaron las piezas guardadas; None en otro caso."""
        if seguimiento.posicion is None or seguimiento.pendientes:
            return None
        datos = deteccion_de_posicion(seguimiento.posicion, seguimiento.dudosas, secuencia)
        clave = (datos["piezas"], datos["dudosas"])
        if clave == self.ultima:
            return None
        piezas_antes = self.ultima[0] if self.ultima else None
        guardar_atomico(self.ruta, datos)
        self.ultima = clave
        if datos["piezas"] == piezas_antes:
            return None    # solo cambiaron las dudosas: se guarda sin avisar
        resumen = ", ".join(f'{p["tipo"]} {p["color"].lower()} {p["casilla"]}' for p in datos["piezas"]) or "ninguna"
        dudas = f'; dudosas: {", ".join(datos["dudosas"])}' if datos["dudosas"] else ""
        return f"Detección guardada en {self.ruta}: {resumen}{dudas}"
