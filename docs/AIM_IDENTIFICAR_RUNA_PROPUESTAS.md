# Propuestas para identificar la runa en AIM separado

## Recomendación corta

La mejor opción para este proyecto, hoy, es usar una **zona específica de pantalla** para la runa o item, idealmente un **slot fijo** de action bar o inventario que no cambie de lugar.

Es la opción más simple de debuggear, la más estable con la arquitectura actual y la que mejor encaja con cómo ya funciona `screen_target_action.py`: se define un rectángulo (`rune_item_area_*`) y el macro hace click en el centro de esa zona antes de aplicar al target en pantalla.

## Contexto actual del código

Hoy el AIM separado:

- ya detecta el **target rojo** en una zona de pantalla dedicada;
- ya puede caer a `.cam` para estimar el punto del target si no ve el marco rojo;
- **no reconoce visualmente la runa**;
- para la runa usa una **zona fija configurada manualmente** y hace click en el centro de esa caja;
- `Mouse->Item` sirve para sembrar rapido un slot fijo `36x36` alrededor del cursor; despues se puede arrastrar y confirmar con `Set item`.

Eso significa que el problema no es tanto "cómo reconocer cualquier runa", sino "cómo ubicar de forma confiable la runa correcta antes del click".

## Opción 1: zona fija de pantalla para la runa

Consiste en definir un rectángulo pequeño sobre un slot concreto y asumir que la runa siempre está ahí.

### Ventajas

- Es la opción más fácil de implementar.
- Es la más fácil de explicar y debuggear paso por paso.
- Los logs son claros: zona configurada o no configurada, bounds locales, bounds en pantalla, captura de esa zona.
- Requiere pocos cambios sobre el flujo actual.
- Si falla, casi siempre el motivo es visible: ventana movida, UI cambiada, slot vacío o mala calibración.

### Desventajas

- Depende de que la runa no cambie de posición.
- Si el usuario mueve barras, inventario o escala UI, hay que recalibrar.
- No valida por sí sola que el item dentro de la zona sea realmente la runa esperada.

### Cuándo conviene

- Cuando podemos reservar un slot fijo solo para esa runa.
- Cuando queremos primero que funcione estable antes de agregar inteligencia extra.

## Opción 2: zona fija + verificación visual por imagen

Consiste en mantener una zona fija, pero además tomar una imagen patrón de la runa y comprobar que dentro de esa zona aparezca ese icono antes de hacer click.

### Ventajas

- Mucho más segura que la zona fija sola.
- Permite distinguir si el slot quedó vacío o si hay otro item distinto.
- Sigue siendo razonablemente simple de debuggear si guardamos:
  - captura de la zona,
  - imagen patrón,
  - puntaje de coincidencia,
  - motivo de rechazo.

### Desventajas

- Es más frágil ante cambios de escala, brillo, zoom o sprite alternativo.
- Exige elegir una técnica de matching y umbrales.
- Si hay overlays, cooldown, selección o iluminación distinta, puede dar falsos negativos.

### Cuándo conviene

- Cuando el slot sigue siendo fijo, pero queremos evitar usar el item incorrecto.
- Como segunda etapa, después de estabilizar bien la zona fija.

## Opción 3: slot fijo relativo a la ventana del juego

Consiste en no guardar coordenadas absolutas de pantalla, sino guardar un slot relativo a la ventana del juego o a un panel estable. Por ejemplo: "primer slot de la hotbar inferior".

### Ventajas

- Resiste mejor que cambie la posición de la ventana en pantalla.
- El modelo mental es más limpio: la runa está en un lugar funcional de la UI, no en un pixel absoluto.
- Hace más legible la configuración si luego queremos documentarla mejor.

### Desventajas

- Igual depende de que la UI interna del juego no cambie.
- Requiere más lógica para anclar la posición a la ventana o a un panel concreto.
- Si el usuario mueve barras dentro del cliente, puede romperse igual.

### Cuándo conviene

- Cuando el usuario mueve la ventana del juego seguido.
- Cuando queremos reducir recalibraciones por desplazamiento externo, pero todavía sin ir a reconocimiento visual completo.

## Opción 4: detección dinámica de runa en inventario o action bar

Consiste en buscar visualmente la runa dentro de una región más grande del inventario o action bar y localizar su icono en tiempo real.

### Ventajas

- En teoría es la solución más flexible.
- Puede tolerar que la runa cambie de slot dentro de una región conocida.
- Permite usar varias runas si luego agregamos varias plantillas.

### Desventajas

- Es la opción más compleja de implementar y mantener.
- Cuesta más debuggear: región de búsqueda, matching, threshold, prioridades, falsos positivos.
- Puede ser lenta o inestable si la UI tiene mucho ruido visual.
- Para este proyecto agrega bastante complejidad antes de resolver el problema principal.

### Cuándo conviene

- Solo si realmente necesitamos tolerar cambios frecuentes de slot.
- Cuando ya tengamos buenas capturas, tooling visual y métricas de matching.

## Opción 5: confirmar por `.cam` o protocolo después del uso

Consiste en usar la runa con zona fija, pero confirmar luego por `.cam` u otra señal si la acción efectivamente ocurrió.

### Ventajas

- Muy útil para debug y validación.
- Ayuda a saber si el click funcionó aunque la detección visual sea limitada.
- Puede generar logs muy buenos: click lanzado, tiempo, respuesta esperada, respuesta observada.

### Desventajas

- No sirve para encontrar la runa antes del click.
- En este proyecto no resuelve la ubicación del item, solo la verificación posterior.
- Puede no distinguir todos los casos solo con protocolo.

### Cuándo conviene

- Como complemento de otra estrategia.
- Especialmente para auditoría, logs y documentos de diagnóstico.

## Comparación rápida

| Opción | Robustez | Complejidad | Facilidad de debug | Recomendación |
|--------|----------|-------------|--------------------|---------------|
| Zona fija manual | Media | Baja | Muy alta | **Sí, primera opción** |
| Zona fija + template | Alta | Media | Alta | **Sí, segunda etapa** |
| Slot relativo a ventana | Media/Alta | Media | Media/Alta | Buena si la ventana se mueve mucho |
| Detección dinámica completa | Alta en teoría | Alta | Baja/Media | No como primer paso |
| Confirmación por `.cam` | Complementaria | Media | Alta | Sí, como validación |

## Qué haría yo en este repo

### Fase 1

Mantener la estrategia de **zona específica de pantalla** para la runa, pero hacerla más fácil de inspeccionar:

- guardar captura de la zona item/runa;
- loggear bounds locales y en pantalla;
- loggear punto exacto de click;
- marcar si la zona estaba vacía, fuera de rango o deshabilitada.

### Fase 2

Agregar **verificación visual dentro de esa misma zona**:

- imagen patrón de la runa;
- score de match;
- motivo claro si no pasa el threshold.

### Fase 3

Agregar **confirmación posterior** por `.cam` o por una señal observable del cliente para saber si la acción realmente se aplicó.

## Conclusión

Si la pregunta es "cuál es la mejor opción para que funcione bien y se pueda debuggear fácil", la respuesta es:

**una parte específica de la pantalla, lo más chica y estable posible, reservada para la runa**.

Después, sobre esa base, conviene sumar verificación visual del icono y confirmación posterior. Pero como punto de partida, la zona fija es la opción con mejor equilibrio entre estabilidad, esfuerzo y facilidad de diagnóstico.
