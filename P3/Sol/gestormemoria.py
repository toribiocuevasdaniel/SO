#!/usr/bin/env python3

from __future__ import annotations

import sys
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

try:
    import tkinter as tk
except ImportError:
    tk = None

MEMORIA_TOTAL       = 2000
UNIDAD              = 100
FICHERO_SALIDA      = "particiones.txt"
ARCHIVO_POR_DEFECTO = "SO.txt"
NOMBRE_HUECO        = "hueco"
OPCION_SALIR        = "0"
FLAG_SIN_GRAFICO    = "--sin-grafico"

# medidas de la ventana grafica (pixeles)
GUI_ANCHO_COL   = 92
GUI_SEPARACION  = 12
GUI_PASO        = GUI_ANCHO_COL + GUI_SEPARACION
GUI_ALTO_MEM    = 500
GUI_MARGEN_X    = 14
GUI_MARGEN_SUP  = 40
GUI_ANCHO_EJE   = 52
GUI_ALTO_LINEA  = 13
COLOR_HUECO     = "#E6E6E6"
PALETA = [
    "#8ECAE6", "#FFB703", "#B5E48C", "#F4A3A3", "#C9B6E4", "#FFD6A5",
    "#9BF6FF", "#FDFFB6", "#CAFFBF", "#FFC6FF", "#BDB2FF", "#A0C4FF",
]



# un proceso leido del archivo (eq=False: se comparan por identidad, los nombres pueden repetirse)
@dataclass(eq=False)
class Proceso:
    nombre: str
    llegada: int
    memoria_pedida: int
    duracion: int
    orden: int                          # posicion en el archivo, para desempatar
    fin: Optional[int] = None           # instante en que termina (se fija al cargarlo)
    memoria: int = field(init=False)    # memoria asignada, ya redondeada

    def __post_init__(self) -> None:
        self.memoria = redondear_unidad(self.memoria_pedida)


# un bloque contiguo de memoria: ocupado por un proceso o hueco libre
@dataclass(eq=False)
class Particion:
    inicio: int
    tamano: int
    proceso: Optional[Proceso] = None

    @property
    def es_hueco(self) -> bool:
        return self.proceso is None

    @property
    def estado(self) -> str:
        return NOMBRE_HUECO if self.es_hueco else self.proceso.nombre


# foto de la memoria en un instante (para el fichero y para el grafico)
@dataclass(frozen=True)
class Instantanea:
    tiempo: int
    particiones: tuple      # (inicio, estado, tamaño) ordenadas por direccion
    eventos: tuple          # ("+" | "-", nombre): quien entra y quien sale


# escribe un mensaje de seguimiento por stderr
def log(mensaje: str) -> None:
    print(f"[Gestor] {mensaje}", file=sys.stderr)


# redondea hacia arriba al multiplo de UNIDAD (195 -> 200)
def redondear_unidad(cantidad: int) -> int:
    return -(-cantidad // UNIDAD) * UNIDAD



# algoritmos de asignacion
# reciben los huecos donde el proceso cabe (nunca vacia); desempate: direccion mas baja


# best fit: el hueco mas pequeno que sirve
def mejor_hueco(candidatos: list[Particion]) -> Particion:
    return min(candidatos, key=lambda h: (h.tamano, h.inicio))


# worst fit: el hueco mas grande
def peor_hueco(candidatos: list[Particion]) -> Particion:
    return min(candidatos, key=lambda h: (-h.tamano, h.inicio))


# opcion del menu -> (nombre, funcion)
ALGORITMOS = {
    "1": ("Mejor hueco (Best Fit)", mejor_hueco),
    "2": ("Peor hueco (Worst Fit)", peor_hueco),
}



# gestion de la memoria (la memoria es una lista de particiones ordenada por direccion)


# memoria nueva: un unico hueco con todo el espacio
def crear_memoria() -> list[Particion]:
    return [Particion(0, MEMORIA_TOTAL)]


# huecos donde cabe un proceso de ese tamano
def huecos_que_caben(memoria: list[Particion], tamano: int) -> list[Particion]:
    return [p for p in memoria if p.es_hueco and p.tamano >= tamano]


# une en uno solo los huecos que quedan contiguos
def fusionar_huecos(memoria: list[Particion]) -> None:
    fusionadas: list[Particion] = []
    for particion in memoria:
        if fusionadas and fusionadas[-1].es_hueco and particion.es_hueco:
            fusionadas[-1].tamano += particion.tamano
        else:
            fusionadas.append(particion)
    memoria[:] = fusionadas


# carga el proceso con el algoritmo elegido; False (sin tocar nada) si no cabe
def asignar(memoria: list[Particion], proceso: Proceso,
            elegir: Callable[[list[Particion]], Particion]) -> bool:
    candidatos = huecos_que_caben(memoria, proceso.memoria)
    if not candidatos:
        return False
    hueco = elegir(candidatos)
    posicion = memoria.index(hueco)
    sobrante = hueco.tamano - proceso.memoria
    # el proceso ocupa el principio del hueco
    hueco.proceso = proceso
    hueco.tamano = proceso.memoria
    # y lo que sobra queda como hueco nuevo justo detras
    if sobrante > 0:
        memoria.insert(posicion + 1, Particion(hueco.inicio + proceso.memoria, sobrante))
    return True


# libera la particion del proceso y fusiona huecos
def liberar(memoria: list[Particion], proceso: Proceso) -> None:
    for particion in memoria:
        if particion.proceso is proceso:
            particion.proceso = None
            break
    fusionar_huecos(memoria)


# foto del estado actual: ((inicio, estado, tamano), ...)
def estado_memoria(memoria: list[Particion]) -> tuple:
    return tuple((p.inicio, p.estado, p.tamano) for p in memoria)



# convierte una linea en un proceso; si esta mal avisa y devuelve None
def parsear_linea(linea: str, numero: int, orden: int) -> Optional[Proceso]:
    campos = linea.split()
    try:
        if len(campos) != 4:
            raise ValueError("se esperaban 4 campos")
        nombre = campos[0]
        llegada, memoria, duracion = (int(c) for c in campos[1:])
        if llegada < 0:
            raise ValueError("instante de llegada negativo")
        if memoria <= 0:
            raise ValueError("la memoria debe ser mayor que 0")
        if duracion <= 0:
            raise ValueError("el tiempo de ejecucion debe ser mayor que 0")
        if redondear_unidad(memoria) > MEMORIA_TOTAL:
            raise ValueError(f"necesita mas de {MEMORIA_TOTAL} y nunca cabria")
    except ValueError as error:
        log(f"Linea {numero} ignorada ({error}): {linea.strip()!r}")
        return None
    return Proceso(nombre, llegada, memoria, duracion, orden)


# lee el archivo de entrada o muere si no se puede
def leer_procesos_o_salir(ruta: str) -> list[Proceso]:
    log(f"Leyendo procesos de '{ruta}'...")
    procesos: list[Proceso] = []
    try:
        with open(ruta, encoding="utf-8-sig") as archivo:
            for numero, linea in enumerate(archivo, start=1):
                if not linea.strip():
                    continue
                proceso = parsear_linea(linea, numero, len(procesos))
                if proceso is not None:
                    procesos.append(proceso)
    except OSError as error:
        print(f"No se pudo leer '{ruta}': {error}", file=sys.stderr)
        sys.exit(1)
    if not procesos:
        print("No hay procesos validos en el archivo de entrada.", file=sys.stderr)
        sys.exit(1)
    log(f"{len(procesos)} procesos validos leidos.")
    return procesos


# ---------------------------------------------------------------------------
# simulacion
# en cada instante: 1) salidas  2) llegadas a la cola  3) admision FIFO mientras quepan
# ---------------------------------------------------------------------------

# proximo instante en el que pasa algo (llegada o fin); None si no queda nada
def siguiente_instante(por_llegar: deque, en_memoria: list[Proceso]) -> Optional[int]:
    instantes = []
    if por_llegar:
        instantes.append(por_llegar[0].llegada)
    if en_memoria:
        instantes.append(min(p.fin for p in en_memoria))
    return min(instantes) if instantes else None


# saca de memoria a los procesos que terminan en t
def procesar_salidas(memoria: list[Particion], en_memoria: list[Proceso], t: int) -> list:
    eventos = []
    terminan = sorted((p for p in en_memoria if p.fin == t), key=lambda p: p.orden)
    for proceso in terminan:
        log(f"t={t}: sale {proceso.nombre}")
        liberar(memoria, proceso)
        en_memoria.remove(proceso)
        eventos.append(("-", proceso.nombre))
    return eventos


# pasa a la cola de espera a los que llegan en t
def procesar_llegadas(por_llegar: deque, en_espera: deque, t: int) -> None:
    while por_llegar and por_llegar[0].llegada == t:
        proceso = por_llegar.popleft()
        log(f"t={t}: llega {proceso.nombre} ({proceso.memoria})")
        en_espera.append(proceso)


# carga procesos de la cola en orden; si el primero no cabe, nadie se adelanta
def admitir_en_espera(memoria: list[Particion], en_espera: deque, en_memoria: list[Proceso],
                      t: int, elegir: Callable) -> list:
    eventos = []
    while en_espera and asignar(memoria, en_espera[0], elegir):
        proceso = en_espera.popleft()
        proceso.fin = t + proceso.duracion
        en_memoria.append(proceso)
        log(f"t={t}: entra {proceso.nombre} (termina en t={proceso.fin})")
        eventos.append(("+", proceso.nombre))
    return eventos


# simula con el algoritmo dado y devuelve una instantanea por cada instante con cambios
def simular(procesos: list[Proceso], elegir: Callable) -> list[Instantanea]:
    procesos = [replace(p) for p in procesos]       # copias: no se tocan los originales
    memoria = crear_memoria()
    por_llegar = deque(sorted(procesos, key=lambda p: (p.llegada, p.orden)))
    en_espera: deque = deque()
    en_memoria: list[Proceso] = []
    historial: list[Instantanea] = []

    while por_llegar or en_espera or en_memoria:
        t = siguiente_instante(por_llegar, en_memoria)
        if t is None:       # no deberia pasar: todo proceso cabe en memoria vacia
            break
        eventos = procesar_salidas(memoria, en_memoria, t)
        procesar_llegadas(por_llegar, en_espera, t)
        eventos += admitir_en_espera(memoria, en_espera, en_memoria, t, elegir)
        if en_espera:
            log(f"t={t}: {en_espera[0].nombre} espera hueco ({len(en_espera)} en cola)")
        if eventos:     # solo se anota si la memoria ha cambiado
            historial.append(Instantanea(t, estado_memoria(memoria), tuple(eventos)))
    return historial


# ---------------------------------------------------------------------------
# salida: fichero y consola
# ---------------------------------------------------------------------------

# ej: "1 [0 P1 300] [300 P2 200] [500 hueco 1500]"
def formatear_linea(instantanea: Instantanea) -> str:
    bloques = " ".join(f"[{inicio} {estado} {tamano}]"
                       for inicio, estado, tamano in instantanea.particiones)
    return f"{instantanea.tiempo} {bloques}"


# escribe una linea por instantanea (sobrescribe el fichero)
def guardar_particiones(historial: list[Instantanea], ruta: str = FICHERO_SALIDA) -> None:
    log(f"Guardando resultado en '{ruta}'...")
    with open(ruta, "w", encoding="utf-8") as archivo:
        for instantanea in historial:
            archivo.write(formatear_linea(instantanea) + "\n")


# imprime las lineas del resultado por pantalla
def mostrar_resultado(historial: list[Instantanea], nombre: str) -> None:
    print(f"\n--- {nombre} ---")
    for instantanea in historial:
        print(formatear_linea(instantanea))
    print(f"\nResultado guardado en '{FICHERO_SALIDA}' ({len(historial)} lineas).")



# visualizacion grafica (tkinter): una columna por instante, direcciones en vertical


# un color por proceso, estable durante toda la ejecucion
def asignar_colores(historial: list[Instantanea]) -> dict:
    colores: dict = {}
    for instantanea in historial:
        for _, estado, _ in instantanea.particiones:
            if estado != NOMBRE_HUECO and estado not in colores:
                colores[estado] = PALETA[len(colores) % len(PALETA)]
    return colores


# direccion de memoria -> coordenada vertical del lienzo
def y_de(direccion: int) -> float:
    return GUI_MARGEN_SUP + direccion * GUI_ALTO_MEM / MEMORIA_TOTAL


# tamaño total del lienzo segun el numero de columnas y eventos
def calcular_dimensiones(historial: list[Instantanea]) -> tuple:
    max_eventos = max(len(i.eventos) for i in historial)
    ancho = 2 * GUI_MARGEN_X + len(historial) * GUI_PASO
    alto = GUI_MARGEN_SUP + GUI_ALTO_MEM + 14 + max_eventos * GUI_ALTO_LINEA + 14
    return ancho, alto


# abre la ventana principal; si no hay tkinter o pantalla devuelve None
def abrir_ventana(titulo: str):
    if tk is None:
        log("tkinter no esta disponible: se omite la visualizacion.")
        return None
    try:
        raiz = tk.Tk()
    except tk.TclError as error:
        log(f"No se pudo abrir la ventana grafica ({error}).")
        return None
    raiz.title(f"Gestor de memoria - {titulo}")
    return raiz


# fila superior con el color de cada proceso
def crear_leyenda(raiz, titulo: str, colores: dict) -> None:
    leyenda = tk.Frame(raiz)
    leyenda.pack(fill="x", padx=6, pady=4)
    tk.Label(leyenda, text=f"{titulo}   |   ").pack(side="left")
    for nombre, color in colores.items():
        tk.Label(leyenda, text=nombre, bg=color, padx=4, relief="solid",
                 borderwidth=1).pack(side="left", padx=2)
    tk.Label(leyenda, text="hueco", bg=COLOR_HUECO, padx=4, relief="solid",
             borderwidth=1).pack(side="left", padx=2)


# eje fijo de la izquierda con las direcciones
def dibujar_eje(eje) -> None:
    for direccion in range(0, MEMORIA_TOTAL + 1, UNIDAD):
        y = y_de(direccion)
        eje.create_line(GUI_ANCHO_EJE - 6, y, GUI_ANCHO_EJE, y)
        eje.create_text(GUI_ANCHO_EJE - 9, y, text=str(direccion),
                        anchor="e", font=("Helvetica", 7))


# lineas horizontales de fondo cada UNIDAD
def dibujar_rejilla(lienzo, ancho_total: int) -> None:
    for direccion in range(0, MEMORIA_TOTAL + 1, UNIDAD):
        y = y_de(direccion)
        lienzo.create_line(0, y, ancho_total, y, fill="#EEEEEE")


# dibuja una particion (proceso o hueco) dentro de su columna
def dibujar_bloque(lienzo, x0: float, x1: float, particion: tuple, colores: dict) -> None:
    inicio, estado, tamano = particion
    es_hueco = estado == NOMBRE_HUECO
    y0, y1 = y_de(inicio), y_de(inicio + tamano)
    lienzo.create_rectangle(x0, y0, x1, y1, outline="#555555",
                            fill=COLOR_HUECO if es_hueco else colores[estado])
    lienzo.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=f"{estado} {tamano}",
                       fill="#888888" if es_hueco else "black", font=("Helvetica", 8))


# escribe debajo de la columna quien entra (+) y quien sale (-)
def dibujar_eventos(lienzo, centro_x: float, instantanea: Instantanea) -> None:
    for k, (signo, nombre) in enumerate(instantanea.eventos):
        entra = signo == "+"
        lienzo.create_text(centro_x, GUI_MARGEN_SUP + GUI_ALTO_MEM + 14 + k * GUI_ALTO_LINEA,
                           text=f"+ {nombre} (entra)" if entra else f"- {nombre} (sale)",
                           fill="#1A7F37" if entra else "#B42318", font=("Helvetica", 8))


# dibuja la columna completa de un instante
def dibujar_columna(lienzo, i: int, instantanea: Instantanea, colores: dict) -> None:
    x0 = GUI_MARGEN_X + i * GUI_PASO
    x1 = x0 + GUI_ANCHO_COL
    centro_x = (x0 + x1) / 2
    lienzo.create_text(centro_x, GUI_MARGEN_SUP - 14, text=f"t = {instantanea.tiempo}",
                       font=("Helvetica", 9, "bold"))
    for particion in instantanea.particiones:
        dibujar_bloque(lienzo, x0, x1, particion, colores)
    dibujar_eventos(lienzo, centro_x, instantanea)


# etiqueta inferior donde se muestra la linea de la columna pulsada
def crear_etiqueta_estado(raiz):
    texto = tk.StringVar(value="Haz clic en una columna para ver su linea de particiones.txt")
    tk.Label(raiz, textvariable=texto, anchor="w", justify="left",
             wraplength=1000, font=("Courier", 9)).pack(fill="x", padx=6, pady=4)
    return texto


# clic en una columna -> muestra su linea; rueda del raton -> desplaza en horizontal
def enlazar_eventos(lienzo, historial: list[Instantanea], texto_estado) -> None:
    def al_hacer_clic(evento) -> None:
        x = lienzo.canvasx(evento.x) - GUI_MARGEN_X
        i = int(x // GUI_PASO)
        if 0 <= i < len(historial) and x - i * GUI_PASO <= GUI_ANCHO_COL:
            texto_estado.set(formatear_linea(historial[i]))

    lienzo.bind("<Button-1>", al_hacer_clic)
    lienzo.bind("<MouseWheel>",
                lambda e: lienzo.xview_scroll(-1 if e.delta > 0 else 1, "units"))
    lienzo.bind("<Button-4>", lambda e: lienzo.xview_scroll(-1, "units"))
    lienzo.bind("<Button-5>", lambda e: lienzo.xview_scroll(1, "units"))


# muestra la evolucion de la memoria en una ventana
def mostrar_grafico(historial: list[Instantanea], titulo: str) -> None:
    log("Abriendo ventana grafica...")
    raiz = abrir_ventana(titulo)
    if raiz is None:
        return
    colores = asignar_colores(historial)
    ancho_total, alto_total = calcular_dimensiones(historial)
    crear_leyenda(raiz, titulo, colores)

    marco = tk.Frame(raiz)
    marco.pack(fill="both", expand=True)
    eje = tk.Canvas(marco, width=GUI_ANCHO_EJE, height=alto_total,
                    bg="white", highlightthickness=0)
    eje.pack(side="left")
    lienzo = tk.Canvas(marco, width=min(ancho_total, 1100), height=alto_total,
                       bg="white", highlightthickness=0,
                       scrollregion=(0, 0, ancho_total, alto_total))
    lienzo.pack(side="left", fill="both", expand=True)
    barra = tk.Scrollbar(raiz, orient="horizontal", command=lienzo.xview)
    barra.pack(fill="x")
    lienzo.configure(xscrollcommand=barra.set)

    dibujar_eje(eje)
    dibujar_rejilla(lienzo, ancho_total)
    for i, instantanea in enumerate(historial):
        dibujar_columna(lienzo, i, instantanea, colores)

    texto_estado = crear_etiqueta_estado(raiz)
    enlazar_eventos(lienzo, historial, texto_estado)
    raiz.mainloop()
    log("Ventana grafica cerrada.")



# consola y punto de entrada


# comprueba los argumentos; devuelve (ruta o None, con_grafico) o muere con el uso
def validar_argumentos(argv: list[str]) -> tuple:
    log("Validando argumentos...")
    resto = [a for a in argv[1:] if a != FLAG_SIN_GRAFICO]
    if len(resto) > 1:
        print(f"Uso: {argv[0]} [archivo_entrada] [{FLAG_SIN_GRAFICO}]", file=sys.stderr)
        sys.exit(1)
    log("Argumentos correctos.")
    return (resto[0] if resto else None), FLAG_SIN_GRAFICO not in argv[1:]


# pregunta la ruta del archivo si no se paso por argumento
def pedir_ruta() -> str:
    try:
        ruta = input(f"Archivo de entrada [{ARCHIVO_POR_DEFECTO}]: ").strip()
    except EOFError:
        ruta = ""
    return ruta or ARCHIVO_POR_DEFECTO


# muestra el menu y devuelve la opcion valida elegida
def pedir_opcion() -> str:
    print("\n===== GESTOR DE MEMORIA (particiones dinamicas) =====")
    for clave, (nombre, _) in ALGORITMOS.items():
        print(f"  {clave}) {nombre}")
    print(f"  {OPCION_SALIR}) Salir")
    while True:
        try:
            opcion = input("Elige una opcion: ").strip()
        except EOFError:        # entrada cerrada (redireccion): salir limpiamente
            return OPCION_SALIR
        if opcion in ALGORITMOS or opcion == OPCION_SALIR:
            return opcion
        print("  Opcion no valida.")


# simula con el algoritmo elegido, guarda el fichero y muestra el resultado
def ejecutar_algoritmo(procesos: list[Proceso], opcion: str, con_grafico: bool) -> None:
    nombre, algoritmo = ALGORITMOS[opcion]
    log(f"Simulando con {nombre}...")
    historial = simular(procesos, algoritmo)
    guardar_particiones(historial)
    mostrar_resultado(historial, nombre)
    if con_grafico:
        mostrar_grafico(historial, nombre)


# punto de entrada del gestor
def main() -> None:
    log("Iniciando gestor de memoria...")
    ruta, con_grafico = validar_argumentos(sys.argv)
    procesos = leer_procesos_o_salir(ruta or pedir_ruta())
    while True:
        opcion = pedir_opcion()
        if opcion == OPCION_SALIR:
            break
        ejecutar_algoritmo(procesos, opcion, con_grafico)
    log("Saliendo.")


if __name__ == "__main__":
    main()