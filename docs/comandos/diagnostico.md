# Diagnóstico de visión y pruebas

## Comparar dos fotos del mismo tablero

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_fotos fotoA.jpg fotoB.jpg
```

## Evaluar pares etiquetados

```powershell
.\.venv\Scripts\python.exe -m herramientas.evaluar_pares datos/verificacion/pares.json
.\.venv\Scripts\python.exe -m herramientas.evaluar_pares datos/verificacion/pares.json --confianza 0.5 --csv resultados/eval.csv
```

## Comprobar la clasificación de color

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_color_hsv --source 1
.\.venv\Scripts\python.exe -m herramientas.probar_color_hsv --imagen datos/imagenes/torres.jpeg --sin-ventana
```

## Ejecutar las pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest -v tests.test_partida_stockfish tests.test_dos_camaras tests.test_fusion_camaras tests.test_oclusion_fusion
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Consulta la [guía de uso](../GUIA_USO.md) para el modo de una cámara y la simulación de observaciones JSON para Pygame.
