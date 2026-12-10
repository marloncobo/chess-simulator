"""Interfaz de calibración, detección y tablero compartido de dos cámaras."""
import multiprocessing as mp
import time

import cv2
import numpy as np

from herramientas.probar_dos_camaras import CamaraSupervisada, panel, texto, vigente
from chess_simulator.captura_vivo import ultimo, leer_ultimo
from chess_simulator.detector_doble import inferir_par
from chess_simulator.fusion_camaras import observar_vista, fusionar, par_valido, FiltroCasillas
from chess_simulator.calibracion import guardar_calibracion, cargar_camara, ruta_calibracion as ruta_comun
from chess_simulator.rutas import CONFIG
from chess_simulator.seguimiento import SeguimientoPorCasilla
from chess_simulator.vision_vivo import homografia
from chess_simulator.diagnostico import diagnosticar
from chess_simulator.exportar_deteccion import ExportadorPosicion
from herramientas.panel_diagnostico import panel_inferior, panel_ayuda


VENTANA = "Dos camaras - deteccion y tablero compartido"
VERTICES = ("a8", "h8", "h1", "a1")


def ruta_calibracion(source):
    return ruta_comun(source, CONFIG)


def guardar(source, resolucion, esquinas, tablero=None, contexto=None):
    guardar_calibracion(ruta_calibracion(source), source, resolucion, esquinas, tablero, contexto)


def cargar(source, resolucion, tablero=None, contexto=None):
    return cargar_camara(source, resolucion, tablero, contexto, modo="doble", directorio=CONFIG)


def punto_original(x, y, indice, forma):
    """Invierte exactamente el encuadre con bandas usado por panel()."""
    alto, ancho = forma[:2]
    escala = min(640 / ancho, 360 / alto)
    w, h = max(1, round(ancho * escala)), max(1, round(alto * escala))
    izq, arriba = indice*640 + (640-w)//2, 120 + (360-h)//2
    if not (izq <= x < izq+w and arriba <= y < arriba+h):
        return None
    return ((x-izq)*ancho/w, (y-arriba)*alto/h)


class SesionDoble:
    def __init__(self, camaras, args):
        self.camaras, self.args = camaras, args
        self.tablero_fisico = getattr(args, "tablero_fisico", None)
        self.contexto = getattr(args, "contexto_calibracion", None)
        self.esquinas = [[], []]
        self.resoluciones = [None, None]
        self.generaciones = [c.reinicios for c in camaras]
        self.filtros = [FiltroCasillas(), FiltroCasillas()]
        self.seguimiento = SeguimientoPorCasilla(espera_vacio=2.)
        self.partida = None
        self.revision = self.secuencia = 0
        self.seleccion = None
        self.congelada = None
        self.ultimas = [None, None]
        self.procedencias = {}
        self.observacion = None
        self.casillas = {}
        self.ayuda = False
        self.mensaje = "Pulse 1 y calibre la camara 1; despues pulse 2 para la camara 2"
        self.movimiento = "Sin movimientos confirmados"
        self.inferencia = 0.
        ruta = getattr(args, "guardar_deteccion", None)
        # Solo con --guardar-deteccion: JSON para brazo_kinova.control.ciclo.
        self.exportador = ExportadorPosicion(ruta) if ruta is not None else None

    def invalidar(self):
        self.revision += 1
        self.ultimas = [None, None]
        self.observacion = None
        self.procedencias = {}
        self.casillas = {}
        self.filtros = [FiltroCasillas(), FiltroCasillas()]
        self.seguimiento.invalidar("Esperando nuevas vistas estables")
        if self.partida is not None:
            self.partida.invalidar()

    def comprobar_camaras(self):
        """Un corte del stream no mueve la cámara: la calibración se conserva.

        Solo se borra si la cámara vuelve con otra resolución, porque entonces
        las esquinas en píxeles ya no corresponden. Un reinicio sí descarta
        los resultados en curso (revisión nueva), que vienen de cuadros viejos.
        Si la cámara se movió de verdad, el usuario recalibra con 1/2.
        """
        for i, camara in enumerate(self.camaras):
            frame = camara.estado.get("frame")
            resolucion = (frame.shape[1], frame.shape[0]) if frame is not None else None
            if camara.reinicios != self.generaciones[i]:
                self.generaciones[i] = camara.reinicios
                self.invalidar()
                if self.esquinas[i]:
                    self.mensaje = (f"Camara {i+1} reconectada; calibracion conservada "
                                    f"(pulse {i+1} si la camara se movio)")
            if resolucion is None or resolucion == self.resoluciones[i]:
                continue
            anterior, self.resoluciones[i] = self.resoluciones[i], resolucion
            if anterior is None:
                continue  # Primera imagen: aún no había nada calibrado con otra resolución.
            self.esquinas[i] = []
            if self.seleccion == i:
                self.seleccion = self.congelada = None
            self.invalidar()
            self.mensaje = (f"Camara {i+1} cambio de resolucion; calibre con {i+1} "
                            "o pulse L si hay una calibracion guardada para esta resolucion")

    def comenzar_calibracion(self, indice):
        if not vigente(self.camaras[indice].estado, time.monotonic()):
            self.mensaje = "No hay imagen reciente en esa camara"
            return
        self.seleccion = indice
        self.congelada = self.camaras[indice].estado["frame"].copy()
        self.esquinas[indice] = []
        self.invalidar()
        self.mensaje = f"Camara {indice+1}: haga clic en el vertice exterior a8"

    def clic(self, evento, x, y, flags, parametro):
        if evento != cv2.EVENT_LBUTTONDOWN or self.seleccion is None:
            return
        i = self.seleccion
        punto = punto_original(x, y, i, self.congelada.shape)
        if punto is None:
            return
        self.esquinas[i].append(punto)
        n = len(self.esquinas[i])
        if n < 4:
            self.mensaje = f"Camara {i+1}: haga clic en el vertice exterior {VERTICES[n]}"
            return
        try:
            homografia(self.esquinas[i])
        except ValueError:
            self.esquinas[i] = []
            self.mensaje = "Vertices invalidos; repita desde a8, h8, h1, a1"
            return
        self.seleccion = self.congelada = None
        self.invalidar()
        try:
            guardar(self.camaras[i].source, self.resoluciones[i], self.esquinas[i], self.tablero_fisico, self.contexto)
            self.mensaje = f"Camara {i+1} calibrada y guardada"
        except OSError:
            self.mensaje = f"Camara {i+1} calibrada; no se pudo guardar en disco"

    def cargar(self):
        try:
            esquinas = [cargar(c.source, r, self.tablero_fisico, self.contexto) for c, r in zip(self.camaras, self.resoluciones)]
        except (OSError, ValueError, KeyError, TypeError):
            self.mensaje = "No se pudo cargar ambas calibraciones; marque con 1 y 2"
            return
        self.esquinas = esquinas
        self.seleccion = self.congelada = None
        self.invalidar()
        self.mensaje = "Calibraciones cargadas; esperando vistas estables"

    def recibir(self, resultado, ahora):
        if resultado["revision"] != self.revision or self.seleccion is not None:
            return False
        vistas = resultado["vistas"]
        actuales = [c.estado for c in self.camaras]
        if not par_valido(vistas, ahora, self.args.max_desfase_ms/1000) or not all(vigente(p, ahora) for p in actuales):
            self.observacion = None
            self.procedencias = {}
            self.casillas = {}
            self.seguimiento.invalidar("Resultados antiguos; posicion conservada")
            if self.partida is not None:
                self.partida.invalidar()
            self.mensaje = "Resultado antiguo descartado; espere imagenes recientes"
            return False
        self.ultimas = vistas
        self.inferencia = resultado["inferencia"]
        self.secuencia += 1
        observaciones = []
        for filtro, vista, esquinas in zip(self.filtros, vistas, self.esquinas):
            movimiento = filtro.evaluar(vista["frame"], esquinas, ahora)
            observacion = observar_vista(vista["detecciones"], esquinas, self.secuencia, movimiento)
            observaciones.append(filtro.verificar_vacios(observacion))
        self.observacion, self.procedencias = fusionar(observaciones, self.secuencia, tablero=self.tablero_fisico,
                                                          max_discrepancia_m=getattr(self.args, "max_discrepancia_m", None))
        self.casillas = diagnosticar(observaciones, self.observacion)
        if self.partida is not None:
            self.partida.recibir(self.observacion, ahora)
        movimiento = self.seguimiento.recibir(self.observacion, ahora, self.procedencias)
        if movimiento:
            self.movimiento = movimiento.texto()
            print(self.movimiento, flush=True)
        self.mensaje = self.seguimiento.estado
        if self.exportador is not None:
            try:
                aviso = self.exportador.procesar(self.seguimiento, self.secuencia)
            except (OSError, ValueError) as error:
                aviso = f"Detección no guardada: {error}"
            if aviso:
                print(aviso, flush=True)
        return True

    def dibujar(self, ahora):
        if not all(v is not None and vigente(v, ahora) for v in self.ultimas):
            self.casillas = {}
        paneles = []
        for i, camara in enumerate(self.camaras):
            estado = camara.estado
            resultado = self.ultimas[i]
            if resultado and vigente(resultado, ahora) and vigente(estado, ahora):
                estado = {**resultado, "fps": camara.estado.get("fps", 0)}
            if self.seleccion == i:
                estado = {"frame": self.congelada, "instante": ahora}
                resultado = None
            frame = estado.get("frame")
            if frame is not None:
                imagen = frame.copy()
                if resultado and vigente(resultado, ahora):
                    for d in resultado["detecciones"]:
                        color = {"BLANCA": (80, 230, 80), "NEGRA": (255, 170, 50)}.get(d["color"], (0, 190, 255))
                        cv2.polylines(imagen, [d["poligono"]], True, color, 2)
                        x, y = map(int, d["punto"])
                        cv2.circle(imagen, (x, y), 4, color, -1)
                        texto(imagen, f'{d["pieza"]} {d["color"]} {d["conf"]:.2f}', (x, max(15, y-10)), color=color)
                if (self.observacion is not None and resultado and vigente(resultado, ahora)
                        and all(v is not None and vigente(v, ahora) for v in self.ultimas)):
                    inversa = np.linalg.inv(homografia(self.esquinas[i])) if len(self.esquinas[i]) == 4 else None
                    for celda, medida in self.observacion.posiciones_fisicas.items():
                        if inversa is None or not any(m["vista"] == i+1 for m in medida["muestras"]):
                            continue
                        x, y, _ = self.observacion.apoyos[celda]
                        px = cv2.perspectiveTransform(np.float32([[[x, y]]]), inversa)[0, 0]
                        xm, ym = medida["xy_m"]
                        delta = medida["discrepancia_m"]
                        detalle = f" d={delta*1000:.1f}mm" if delta is not None else " unilateral"
                        if medida["dentro_tolerancia"] is False:
                            detalle += " FUERA TOL."
                        casilla = chr(97+celda[1])+str(8-celda[0])
                        texto(imagen, f"{casilla} X={xm:.3f} Y={ym:.3f}m{detalle}",
                              (int(px[0]), max(15, int(px[1])+20)), color=(80, 255, 255))
                for n, p in enumerate(self.esquinas[i]):
                    xy = tuple(map(int, p))
                    cv2.circle(imagen, xy, 5, (100, 255, 100), -1)
                    texto(imagen, VERTICES[n], xy, color=(100, 255, 100))
                if len(self.esquinas[i]) == 4:
                    inversa = np.linalg.inv(homografia(self.esquinas[i]))
                    for n in range(9):
                        for extremos in ([[n, 0], [n, 8]], [[0, n], [8, n]]):
                            pts = cv2.perspectiveTransform(np.float32(extremos).reshape(-1, 1, 2), inversa)
                            cv2.line(imagen, tuple(np.rint(pts[0, 0]).astype(int)),
                                     tuple(np.rint(pts[1, 0]).astype(int)), (70, 160, 140), 1)
                estado = {**estado, "frame": imagen}
            vista = panel(estado, i+1, camara.source, ahora, camara.reinicios)
            texto(vista, "CALIBRANDO (imagen fija)" if self.seleccion == i else
                  ("Calibrada" if len(self.esquinas[i]) == 4 else f"Pulse {i+1} para calibrar"), (12, 110))
            paneles.append(vista)
        if self.ayuda:
            abajo = panel_ayuda()
        else:
            abajo = panel_inferior(self.seguimiento.posicion, self.casillas,
                                   self.seguimiento.dudosas, self.inferencia,
                                   self.mensaje, self.movimiento)
        return np.vstack([np.hstack(paneles), abajo])


def ejecutar(args):
    ctx = mp.get_context("spawn")
    camaras = [CamaraSupervisada(ctx, *config, timeout=args.timeout) for config in args.configuraciones]
    sesion = SesionDoble(camaras, args)
    entrada, salida, parar = ctx.Queue(1), ctx.Queue(1), ctx.Event()
    proceso = ctx.Process(target=inferir_par, args=(args.modelo, entrada, salida, parar, args.confianza), daemon=True)
    listo, ocupado, enviado, desde = False, False, None, time.monotonic()
    fallo = None
    tablero_partida = None
    try:
        if getattr(args, "stockfish", None) is not None:
            from chess_simulator.partida_stockfish import PartidaStockfish
            from chess_simulator.tablero_pygame import TableroPartida

            sesion.partida = PartidaStockfish(args.stockfish)
            tablero_partida = TableroPartida()
        for camara in camaras:
            camara.iniciar()
        proceso.start()
        cv2.namedWindow(VENTANA, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(VENTANA, 1152, 837)
        cv2.setMouseCallback(VENTANA, sesion.clic)
        while True:
            ahora = time.monotonic()
            for camara in camaras:
                camara.actualizar(ahora)
            sesion.comprobar_camaras()
            resultado = leer_ultimo(salida)
            if resultado:
                if "error" in resultado:
                    fallo = resultado["error"]
                elif "listo" in resultado:
                    listo = True
                else:
                    ocupado = False
                    sesion.recibir(resultado, time.monotonic())
            if not proceso.is_alive() and fallo is None:
                fallo = "Detector detenido. Cierre y vuelva a iniciar la prueba."
            if ocupado and ahora-desde > 45:
                fallo = "Detector sin respuesta. Cierre y vuelva a iniciar la prueba."
            paquetes = [c.estado for c in camaras]
            habilitado = (sesion.seleccion is None and all(len(e) == 4 for e in sesion.esquinas))
            valido = par_valido(paquetes, time.monotonic(), args.max_desfase_ms/1000)
            firma = (sesion.revision, tuple(p.get("instante") for p in paquetes))
            nuevos = enviado is None or firma[0] != enviado[0] or all(a != b for a, b in zip(firma[1], enviado[1]))
            if listo and not fallo and not ocupado and habilitado and valido and nuevos:
                ultimo(entrada, {"revision": sesion.revision, "paquetes": paquetes})
                enviado, ocupado, desde = firma, True, ahora
            if fallo:
                sesion.observacion = None
                sesion.mensaje = fallo
                sesion.procedencias = {}
                sesion.casillas = {}
                sesion.seguimiento.invalidar(fallo)
            elif not listo and sesion.seleccion is None:
                sesion.mensaje = "Cargando modelo; puede calibrar con 1 y 2"
            elif habilitado and not valido:
                sesion.observacion = None
                sesion.mensaje = "Faltan dos imagenes recientes o el desfase supera el umbral"
                sesion.seguimiento.invalidar(sesion.mensaje)
                sesion.procedencias = {}
                sesion.casillas = {}
            if sesion.partida is not None:
                aviso = None
                if fallo or not listo or not habilitado or not valido:
                    sesion.partida.invalidar()
                    aviso = sesion.mensaje
                sesion.partida.actualizar()
                if not tablero_partida.actualizar(sesion.partida, aviso):
                    break
            sesion.seguimiento.comprobar_conexion(ahora)
            cv2.imshow(VENTANA, sesion.dibujar(time.monotonic()))
            tecla = cv2.waitKey(15) & 0xFF
            if tecla in (27, ord("q"), ord("Q")):
                break
            if tecla in (ord("1"), ord("2")):
                sesion.comenzar_calibracion(tecla-ord("1"))
            elif tecla in (ord("l"), ord("L")):
                sesion.cargar()
            elif tecla in (ord("r"), ord("R")):
                for camara in camaras:
                    camara.reiniciar(time.monotonic())
            elif tecla in (ord("h"), ord("H")):
                sesion.ayuda = not sesion.ayuda
            elif tecla in (ord("s"), ord("S")):
                sesion.seguimiento = SeguimientoPorCasilla(espera_vacio=2.)
                sesion.movimiento = "Sin movimientos confirmados"
                sesion.invalidar()
            if cv2.getWindowProperty(VENTANA, cv2.WND_PROP_VISIBLE) < 1:
                break
    except KeyboardInterrupt:
        pass
    finally:
        parar.set()
        if tablero_partida is not None:
            tablero_partida.cerrar()
        if sesion.partida is not None:
            sesion.partida.cerrar()
        for camara in camaras:
            camara.cerrar()
        if proceso.pid is not None:
            proceso.join(timeout=.5)
            if proceso.is_alive():
                proceso.terminate()
                proceso.join(timeout=2)
            if proceso.is_alive():
                proceso.kill()
                proceso.join(timeout=2)
            proceso.close()
        for cola in (entrada, salida):
            cola.cancel_join_thread()
            cola.close()
        cv2.destroyAllWindows()
