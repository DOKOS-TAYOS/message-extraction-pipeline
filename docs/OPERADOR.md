# Manual de uso para el negocio

Este manual está pensado para quien recibe y prepara los pedidos. No hace falta saber programar ni instalar nada en el ordenador: basta con el navegador y las credenciales que proporciona el responsable técnico.

## 1. Entrar en el panel

Abre la dirección web del servicio e introduce tus credenciales. Si está instalado en el ordenador Windows que utilizas para los pedidos, abre **Message Extraction Pipeline** desde el menú Inicio o visita <http://127.0.0.1:8000/>. No necesitas acceder al dominio público del webhook. Hay cuatro secciones: **Pedidos**, **Flujo**, **Revisiones** y **Estado**. En Pedidos encontrarás los pedidos abiertos primero y enlaces para consultar más páginas. El contador indica también si hay mensajes pendientes de procesar.

El programa recibe mensajes nuevos de WhatsApp o de las otras fuentes configuradas por el responsable técnico, pero no responde al cliente ni confirma existencias. Sigue utilizando el canal habitual para aclarar dudas.

El panel tiene modo oscuro por defecto y un selector de tema. En **Flujo** puedes observar la recepción y seleccionar un lote para ver su cronología real, los tipos de datos pseudonimizados, los tiempos y el resultado. En **Estado** puedes comprobar la disponibilidad del worker y la cola. Ambas vistas permiten pausar la actualización automática. El historial antiguo puede carecer de trazas. No confundas una propuesta con un pedido ya guardado.

La barra lateral se puede plegar. El buscador filtra los últimos lotes;
las etapas y eventos se despliegan al pulsar sobre ellos. El estado de cada
etapa procede del backend.

## 2. Revisar una propuesta

Un contacto puede tener varias revisiones pendientes. Resuelve la más antigua
primero. Si una propuesta posterior depende de otra que has cambiado o ignorado,
verás "Contexto desactualizado". Pulsa **Reprocesar (nueva llamada)** para
generar una propuesta con el contexto actualizado; puede consumir otra llamada
a la API. No se guarda automáticamente. Si el mensaje no corresponde a ningún
pedido, puedes ignorarlo cuando ya no tenga lotes anteriores pendientes.

1. Pulsa **Revisar** directamente en un lote del flujo o entra en **Revisiones** desde el contador. Las tarjetas de revisión son enlaces completos; **Siguiente revisión** abre la primera que no esté bloqueada.
2. Lee todos los mensajes originales y las incidencias que señala el programa. Si hay un pedido abierto, comprueba también sus líneas anteriores.
3. Compara el contexto anterior y la propuesta editable en la misma pantalla. La columna Antes muestra la cantidad del producto seleccionado en el contexto. Corrige productos, cantidades y fecha; usa **Añadir producto** o **×** para modificar líneas. Sin JavaScript, utiliza las filas vacías y borra producto y cantidad para eliminar una línea.
4. Selecciona la acción adecuada:

| Botón | Cuándo utilizarlo |
| --- | --- |
| Guardar y siguiente | Las líneas y la fecha representan lo que el cliente ha solicitado. |
| Ignorar mensajes | Son un saludo, una consulta u otro mensaje que no modifica el pedido. |
| Cancelar pedido completo | El cliente ha cancelado todo su pedido abierto. |
| Cerrar anterior y crear otro | El cliente solicita un nuevo pedido independiente del anterior. |

Si no está claro si el mensaje amplía el pedido anterior o inicia otro, el
panel ofrece dos opciones: **Actualizar pedido anterior** y **Nuevo pedido
independiente**. Cada opción tiene su propia propuesta, si hay productos y
cantidades con evidencia suficiente. La primera conserva las líneas anteriores
y aplica los cambios; la segunda empieza desde cero y no hereda la fecha
anterior. Revisa los avisos y corrige la opción elegida antes de confirmar.
Cambiar de opción descarta las ediciones sin guardar. La segunda opción
cierra el pedido anterior y abre otro; no lo sobrescribe. Si faltan datos,
completa la propuesta manualmente o consulta al cliente. Estas revisiones
siempre requieren una decisión humana.

Puedes pulsar **Reprocesar** en una revisión lista o desactualizada para
solicitar una nueva extracción con el contexto vigente. Esto puede consumir
otra llamada a la API. Las revisiones antiguas sin propuesta no se recalculan
automáticamente al actualizar el programa.

Tras guardar o ignorar, se abre la primera revisión no bloqueada entre las 100 mostradas, o vuelve al listado si no queda ninguna disponible. Reprocesar vuelve al listado. No se aprueba automáticamente ninguna revisión posterior.

Ejemplo: si pide 3 kg de tomate y después escribe «mejor 5 kg», el pedido final debe contener 5 kg, no 8 kg. Si no está claro qué quiere, consulta al cliente antes de confirmar.

## 3. Cerrar y exportar pedidos

En **Pedidos**, pulsa **Cerrar** cuando un pedido se haya entregado al flujo comercial acordado. Un pedido cerrado sigue apareciendo en las exportaciones; cerrarlo permite que el siguiente pedido del cliente sea independiente.

Para generar el archivo, selecciona opcionalmente una fecha de entrega y pulsa **Descargar**. El formato (Excel o JSON) depende de la configuración acordada con el responsable técnico. Se incluyen los pedidos abiertos y cerrados no cancelados. Si no hay fecha de entrega, el pedido aparece en la exportación sin filtro.

**Importante:** la descarga contiene una fotografía del estado actual. No vuelvas a importar el mismo listado en otro programa sin comprobar qué pedidos ya se han tramitado. Si un cliente modifica un pedido que ya has exportado, avisa a la persona que gestiona su entrega.

## 4. Si algo no funciona

| Situación | Qué hacer |
| --- | --- |
| El mensaje aún no aparece | Espera a que se procese el lote y actualiza la página. Revisa los contadores. |
| No puedo descargar el Excel | Resuelve las revisiones y mensajes pendientes. Si sigue fallando, contacta con soporte. |
| El modelo se equivoca | Corrige la propuesta antes de guardarla y comunica el ejemplo al responsable técnico. |
| Se cae el servicio | Continúa gestionando los pedidos manualmente y avisa al responsable técnico. |

No compartas credenciales, archivos Excel ni datos de clientes con personas no autorizadas. La decisión comercial final sigue siendo del negocio, incluso cuando el sistema propone una interpretación válida.

Con JavaScript habilitado, el editor de revisión permite añadir líneas hasta
240 filas en total (incluidas las filas existentes), dentro del límite de
campos del formulario. Si se alcanza el límite, revisa el alcance del pedido.
