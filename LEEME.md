# ChatRoom de GTS

Módulo de Odoo para atender WhatsApp desde Odoo, contra el portal de Alma.

**Arquitectura decidida el 19-11-2026** (ver la memoria de Óscar,
`chatroom-19-arranque.md`, que tiene el traspaso completo):

- Se construye **sobre el `mail_gateway` de la OCA** (`github.com/OCA/mail`,
  rama 19.0), **por dependencia y no copiándolo**. Es un sistema de enchufes:
  `gateway_type` es una Selection vacía y el base resuelve
  `self.env[f"mail.gateway.{gateway_type}"]`. Añadimos el tipo `alma` sin
  tocar nada suyo, así que sus actualizaciones no pueden pisarnos.
- **Licencia AGPL-3**, heredada de ellos.
- **El repositorio es PÚBLICO.** La dirección del portal y las claves van en
  campos de configuración, **nunca en el código**: así un módulo que se lleven
  no sirve de nada sin saber contra qué conecta.

## Módulos puente: tickets y proyectos (David 11-12-2026)

**REGLA DE DAVID: el ChatRoom base sale limpio y TODO lo demás va en módulos
aparte, opcionales.** Que algo de tickets no pueda estropear el ChatRoom de
quien no usa tickets. La 0.27.0 lo metió en el base y en GTS Racing dio un
error al actualizar; la **0.27.1** lo saca (el base queda como la 0.26.2,
más un arreglo del Panel).

- **`gts_chatroom_vinculo`** («Vínculos», no se instala sola: la arrastran
  los puentes). `gts.chatroom.vinculo` ata una conversación a una ficha y,
  mientras esté activo, **copia cada mensaje** a su historial como nota
  interna (sin `message_post`: no se avisa a seguidores ni se manda correo al
  cliente). Deja de copiar al dar la conversación por resuelta, al cerrar la
  ficha o con «Dejar de copiar». Estima el tiempo atendido (tramos con
  mensajes del equipo; un silencio de más de 15 min corta). Botones
  «Vincular» e «Imputar horas» en la cabecera, y «¿Imputar horas?» al
  resolver una vinculada: la cifra la pone quien atendió.
- **`gts_chatroom_helpdesk`** («Tickets», Enterprise): ticket nuevo o uno
  abierto del cliente; horas al ticket. Depende de Vínculos y de
  `helpdesk_timesheet`, **no** del de Proyectos.
- **`gts_chatroom_project`** («Proyectos»): una tarea (o crearla); horas a la
  tarea; botón «WhatsApp» en tarea y proyecto.

## «Soy José»: el nombre de quien envía en la plantilla (19.0.0.27.2-27.3)

En los datos de una plantilla, «De dónde sale» tiene una tercera opción,
**«Quien la envía»**: se rellena SOLO con el nombre del empleado que la manda (su ficha de
Empleado; si no tiene, el de su usuario) desde
«Nueva conversación», SIEMPRE con el nombre de pila (0.27.4: «José» y no «José
Francisco Villatobas»). Para «Hola {{1}}, soy {{2}}» en GTS Racing, donde
escriben José o David.

## Sin saldo (19.0.0.28.1-28.2, David 11-12-2026)

«Saldo: 0 CR» parpadea en rojo en la barra. El cartel rojo de cuenta cortada
ya no sale arriba del lateral («está un poco feo ahí»), solo en el sitio del
cuadro de escribir, y lleva **Recargar** (copia el código y abre la tienda,
`mail.gateway.gts_url_recarga`) además de «Ya he recargado, comprobar».
Pendiente de decidir: si recarga cualquier operador o solo el administrador.

**0.28.3:** se enseña `saldo_real` del portal (puede ser negativo) en la barra,
el cartel y la pantalla Saldo; `saldo_disponible` (0 como mínimo) es solo lo
que mira el corte. GTS Racing iba a −79 y su barra decía 0: recargó 10 y
siguió cortada sin saber por qué.

## Notas internas (19.0.0.22.0)

En una conversación del ChatRoom, un mensaje que empieza por **`/nota`** es una
nota interna: el cliente no la ve, no sale al portal y no cambia el relevo.
Se ve como «🔒 Nota interna · el cliente no la ve». Con **@** se puede mencionar
a cualquiera que atienda el buzón de esa conversación, aunque no esté en ella:
entra como miembro y le llega el aviso. Sirve para pedir ayuda a un compañero
sin pasarle la conversación.

## Solo se escribe en lo que es tuyo (19.0.0.23.0)

Para escribir al cliente, la conversación tiene que estar asignada a ti.
- En la bandeja, con la IA, contestada sin dueño o resuelta, el cuadro de
  escribir se cambia por «Atender: me la quedo».
- En la de un compañero, el cuadro se queda solo para notas internas, con el
  aviso «La atiende …» y el botón «Quedármela yo». El servidor rechaza lo que
  no empiece por `/nota`.

## Antes de subir

    ~/venv/bin/python tools/sin_secretos.py

Impide subir la dirección del portal, claves, secretos escritos a mano y
teléfonos españoles reales. En un repositorio público un descuido no se
arregla borrando el commit: para cuando se ve, ya está copiado e indexado.

## Probar sin el portal: `tools/simular_portal.py`

Hace de portal contra la URL de entrada de una pasarela: construye los eventos
con la forma exacta del contrato de abajo, los firma igual que espera el
controlador y los manda. **La URL y el secreto van por variable de entorno,
nunca en el fichero.** Escenarios: `cliente`, `ia`, `escala`, `movil`,
`estado`, `acuse`, `repetido`, `eco`, `viejo` y `recorrido` (todos seguidos).
`--solo-imprimir` enseña la petición sin mandarla; `--firma-mala` y
`--desfase 400` tienen que ser rechazadas.

    export ALMA_URL_ENTRADA='<la URL de entrada de la ficha>'
    export ALMA_SECRETO='<el secreto de la ficha>'
    export ALMA_NUMERO=15555550100        # el número de la pasarela
    python3 tools/simular_portal.py recorrido

## El bucle de eco del 21-11-2026 (arreglado en 0.3.7)

**Qué pasó.** David contestó desde Odoo; el POST a `/api/odoo/enviar` iba
DENTRO de la transacción del mensaje, y el portal mandaba el eco por el
webhook ANTES de contestar el 202. El eco se publicaba (sin reenviarse: ya
llevaba `no_gateway_notification`) y escribía la fila del canal; la
transacción de David chocaba con ella al terminar (`SerializationFailure`) y
Odoo **reintentaba la petición entera** (`odoo/service/model.py`, `retrying`,
hasta 5 veces con espera aleatoria creciente): deshacía el mensaje en la base,
pero el POST ya había salido, y lo repetía con OTRA notificación, OTRA
`Idempotency-Key` y otro WhatsApp. Por eso el mensaje de David no está en la
base y sí sus ecos, y por eso faltan ids de mensaje y de notificación.

**Las defensas, independientes:**

1. **El envío va en `cr.postcommit`**, como los webhooks del propio Odoo:
   sale una vez y solo si el mensaje ya está guardado; un rollback lo cancela.
   El resultado se escribe en un cursor nuevo, y si choca con el webhook se
   reintenta ESCRIBIR, nunca enviar.
2. **Lo que entra del portal no sale nunca**: se publica con
   `no_gateway_notification` y `alma_entrante`, y `_send` corta cualquier
   mensaje con `alma_origen` o `alma_mensaje_id` (queda «cancelado» a la vista).
3. **El eco de lo que mandó Odoo se reconoce** por el id: el portal devuelve
   en `mensaje.id` el mismo `mensaje_id` del 202 (Carlos), guardado en
   `mail.notification.gateway_message_id`. Puede llegar antes de que esté
   guardado; entonces se vería dos veces, pero no sale (defensa 2). Los
   **acuses** con ese id siguen llegando a su notificación.
4. **Una pasarela desintegrada no envía**: es el freno de mano y corta las
   dos direcciones (el 21-11 salió un mensaje después de desintegrarla).
5. Del portal (Carlos): ya no reenvía a Odoo lo que entra por `/enviar`, y
   frena con **429 `posible_bucle`** el mismo texto al mismo destinatario 3
   veces en 5 minutos.

**Comprobarlo sin el portal:** con la pasarela integrada y el teléfono
FICTICIO del simulador (nunca uno real: si fallara, saldría un WhatsApp),

    python3 tools/simular_portal.py eco

y en Odoo: el mensaje sale como la empresa, origen «Equipo, desde el ChatRoom»,
y **no tiene notificación de pasarela** (`mail.notification` con
`notification_type = gateway` y ese mensaje: cero); en el log no aparece
ninguna llamada a `/api/odoo/enviar`. Con `--mensaje-id <gateway_message_id>`
de un envío de Odoo, además no aparece dos veces. Las pruebas unitarias están
en `gts_chatroom/tests/test_eco.py`.

**Odoo no sigue redirecciones del portal (0.3.5).** Medido el 21-11-2026: las
rutas `/api/odoo/*` de la dirección configurada contestaban `307` a `/login`
(no llegaban al código del portal) y Odoo, siguiéndola, leía la página de
login como «ningún evento»: «Recuperados 0 eventos» sin error. Ahora una
respuesta que no sea 2xx con JSON es un error a la vista (en «Recuperar», en
el mensaje que sale, en el relevo) y en el log del cron.

**El controlador de la OCA contesta `200 {}` también cuando rechaza la firma**
(o no encuentra la pasarela, o no está integrada): un 200 no prueba que haya
entrado. Se mira en Odoo, o en el log («could not be verified»).

## La cola («Conversaciones» y «Esperando»)

- **Conversaciones**: kanban agrupado por la cola derivada, en este orden:
  Esperando, Contestada sin asignar, Asignada, Con la IA, Resuelta. «Esperando»
  sale arriba siempre, también vacía. La tarjeta abre la conversación en
  Discuss. No se arrastra entre columnas: la cola se cambia con los botones.
- **Esperando (N)**: solo las que esperan, la que más lleva arriba. El número
  lo pone el servidor al cargar los menús: **se actualiza al recargar la
  página, no en vivo** (en vivo necesita un componente en la barra superior, y
  un fallo ahí deja el backend en blanco; ya pasó una vez).
- **Atender**: me la quedo. Relevo a una persona, asignada a mi correo (o a mi
  usuario si no tengo correo), y abre la conversación.
- **Devolver a la IA** y **Resuelta**. «Resuelta» **se niega si el último
  mensaje es del cliente**: esconder una conversación sin contestar la vuelve
  invisible. Se contesta, o se devuelve a la IA.
- **Los tres botones avisan primero al portal** (`/api/odoo/relevo`). Si el
  portal no contesta o dice que no, **la conversación no cambia en Odoo** y se
  enseña el motivo: la copia de Odoo nunca se adelanta al portal. Si lo acepta,
  queda una línea en la conversación («Ana atiende la conversación»).
- **Aviso al entrar en espera (0.3.8)**: en el momento en que una conversación
  pasa a «Esperando», un aviso emergente fijo («WhatsApp: alguien espera») a
  los miembros de la pasarela (o al responsable si no hay). Es el
  `simple_notification` del bus de Odoo: **sin JavaScript nuestro**. Sale una
  vez al entrar, no con cada evento. Sin sonido. Solo lo ve quien tenga Odoo
  abierto en ese momento; para lo demás está lo de abajo.
- **Aviso cuando nadie la coge**: pasados N minutos en «Esperando» (5 por
  defecto; Ajustes → ChatRoom, con el responsable), una **actividad** al
  responsable —el administrador si no hay ninguno—. Es un registro que se
  queda, no una notificación que pasa. Va en la **ficha del contacto**, con el
  enlace a la conversación: en un canal de Discuss no se puede, porque crearla
  intenta añadir al responsable como seguidor y Discuss lo prohíbe. Se cierra
  sola cuando la conversación sale de «Esperando». La dispara la propia
  conversación al entrar en espera; un cron cada 15 minutos hace de red.

## El contrato con el portal (versión 0.3, REVISADO POR CARLOS el 21-11-2026)

Lo acordado el 19-11-2026, con los huecos rellenados por Odoo. **Lo marcado con
⚠ lo he decidido yo para poder escribir el código, y el portal tiene que
confirmarlo o corregirlo.** Todo lo que lee el evento está en una sola función,
`_alma_leer_evento`, para que un cambio de nombre se toque en un sitio.

### Portal → Odoo: `POST <URL de entrada>`

La URL de entrada sale en la ficha de la pasarela (`/gateway/alma/<clave>/update`).

Firma (confirmada): `X-Alma-Ts: <segundos unix>` y
`X-Alma-Firma: sha256=<hex>`, donde el hex es HMAC-SHA256 con el secreto de la
pasarela sobre `<ts>.<cuerpo crudo>` —el crudo, no el JSON reserializado—.
Fuera de ±5 minutos se rechaza.

```json
{
  "tipo": "mensaje | acuse | estado",
  "emitido_en": "2026-11-19T10:00:00Z",
  "numero": "<número emisor>",
  "conversacion": {"id": "...", "contacto": {"telefono": "...", "nombre": "..."}},
  "mensaje": {"id": "...", "de": "contacto | ia | operador | movil | sistema",
              "texto": "...",
              "adjuntos": [{"nombre": "...", "mime": "...", "url": "... o null"}]},
  "acuse": {"mensaje_id": "...", "estado": "en_cola | salio | entregado | leido | fallido",
            "alma_motivo": "...", "detalle": "..."},
  "estado": {"relevo": "ia | humano | resuelta", "asignado_a": "<correo> o null",
             "espera": true, "motivo_relevo": "..."}
}
```

- `numero` tiene que ser el de la pasarela; si no, se descarta.
- `mensaje.de`, cinco valores: `contacto` es el cliente; `ia` y `sistema`
  salen firmados como «Alma (IA)»; `operador` (desde el ChatRoom del portal) y
  `movil` (el dueño desde su propio WhatsApp) salen como la empresa. El valor
  se guarda en `mail.message.alma_origen`: agrupar para enseñar es de Odoo,
  pero la información no se pierde.
- **Adjuntos: hoy el portal no guarda los ficheros y la `url` llega `null`**
  (Meta los borra a los 7 días). Odoo enseña «Se recibió una imagen, pero el
  fichero no está disponible». Cuando el portal los guarde, la `url` será suya
  y se descargan con el mismo `Bearer`, hasta 25 MB.
- **La cola se deriva en Odoo de las piezas**, nunca la manda hecha el portal:
  `esperando` = humano, sin asignar y `espera`; `contestada` = humano, sin
  asignar y sin `espera` (el dueño contestó desde el móvil antes de que nadie
  la cogiera: el caso que con cuatro etiquetas se perdía).
- Los repetidos se descartan por `mensaje.id`. El estado de un evento más
  viejo no pisa al de uno más nuevo.
- **`mensaje.cuando`** (ISO; confirmado por Carlos el 21-11-2026): la hora real
  del mensaje. Hace falta para lo recuperado por `/desde`, donde todos los eventos
  de una respuesta traen el mismo `emitido_en`; sin ella salen en Discuss con
  la hora de la recuperación. Si no viene, se usa `emitido_en`.

### Odoo → portal: `POST <URL del portal>/api/odoo/enviar`

`Authorization: Bearer <token>` e `Idempotency-Key: odoo-<uuid de la base>-<id>`.

```json
{"numero": "...", "conversacion_id": "... o null", "a": "<teléfono>",
 "texto": "...", "operador": "<nombre de quien escribe>"}
```

**Existe en el portal (Carlos, 21-11-2026).** Respuesta
`202 {mensaje_id, estado: "en_cola"}`; `conversacion_id` **puede no venir**.
La misma `Idempotency-Key` repetida devuelve lo de la primera vez con
`repetido: true` y no envía otra vez: Odoo lo trata como éxito y no duplica
nada. `operador` se manda aunque el portal todavía no lo guarde.

- Un error con `alma_motivo` se enseña en el mensaje con su texto en
  castellano. `numero_desconocido` (404): «El número de WhatsApp configurado en
  la pasarela no pertenece a la cuenta del portal de Alma. Revisa la
  configuración.»
- **401 seco**, sin cuerpo útil (clave revocada, inexistente o ausente): «El
  portal de Alma no acepta la clave de esta pasarela. Revisa la clave en la
  configuración.» Vale para todas las llamadas.
- **Odoo no reintenta nada solo.** El portal todavía no se protege de
  duplicados y un timeout no dice si el mensaje salió: el envío fallido se
  queda en «fallido» a la vista y lo reenvía una persona.
- **Adjuntos (desde la 21.0, acordado con Carlos el 04-12-2026):**
  `"adjuntos": [{"nombre", "mime", "tamano", "url"}]` y `"texto"` o `null`.
  La `url` es `/web/content/<id>?access_token=…&download=true` y el portal
  solo la descarga si es del Odoo registrado en la cuenta. **El origen sale
  del dominio por el que llama el portal** (se guarda de cada evento firmado
  en `ir.config_parameter` `gts_chatroom.origen.<id de la pasarela>`), NO de
  `web.base.url` ni de `webhook_url`, que en la OCA es un compute sin guardar
  de `web.base.url` y cambia cuando entra un administrador por otro dominio
  (arreglado en la 21.3). De vuelta, `mensaje_id` + `mensajes[]`. Los
  límites de Meta se comprueban antes: lo que no cabe falla a la vista.

### Odoo → portal: `POST <URL del portal>/api/odoo/relevo` (confirmado por Carlos el 21-11-2026)

Lo mandan los botones Atender, Devolver a la IA y Resuelta. `Authorization:
Bearer <token>` e `Idempotency-Key: odoo-<uuid de la base>-relevo-<id del
canal>-<uuid>` (una por pulsación). El cuerpo se construye solo en
`_alma_cuerpo_relevo`:

```json
{"numero": "...", "conversacion_id": "...", "relevo": "humano | ia | resuelta",
 "asignado_a": "<correo> o null", "operador": "<nombre de quien pulsa>"}
```

`asignado_a` solo va con `humano`: el correo del usuario, o su usuario de
entrada si no tiene correo. Sin `conversacion_id` (canal que nunca recibió
uno) el botón no llama y lo explica.

- **Respuesta**: ⚠ **lo propone Odoo**: cualquier 2xx es «aceptado». Si trae
  `{"estado": {relevo, asignado_a, espera, motivo_relevo}, "emitido_en": ...}`
  se copia eso (manda el portal); si no, se copia lo que se pidió. Como el
  portal acaba de aceptarlo, no se descarta por «viejo» aunque los relojes no
  casen.
- **Operador que no es miembro de la cuenta**: con `relevo: "humano"` y un
  `asignado_a` que el portal no conoce, el error lleva dentro el correo literal
  (el caso del primer día, con todos los operadores). Se enseña «<correo> no
  está dado de alta en el portal de Alma. Pide que te den de alta y vuelve a
  intentarlo.» ⚠ **La forma exacta de ese error no está cerrada**: el correo se
  busca en `detalle` y en `alma_motivo`; si no aparece, se enseña el error tal
  cual. Todo en `_alma_texto_error_relevo`.
- Cualquier error: **la conversación no cambia en Odoo** y la persona ve el
  motivo.

### Odoo → portal: `GET <URL del portal>/api/odoo/desde?numero=...&desde=<ISO>`

**Existe en el portal (Carlos, 21-11-2026).** Devuelve
`{"eventos": [...], "truncado": bool, "hasta": "<ISO>"}`, cada evento con la
forma de la entrada y su bloque de estado. Con `truncado: true` (tope de 500)
Odoo vuelve a pedir desde `hasta`, como mucho 10 vueltas; lo que quede, en la
siguiente pasada.

- **`mensaje.estado`** (Carlos, 21-11-2026): cada mensaje de `/desde` trae su
  último estado (en_cola, salio, entregado, leido, fallido), **también los que
  mandó Odoo**. Uno nuestro no se publica otra vez, pero su estado se aplica a
  su notificación: una recuperación desatasca un envío cuyo acuse se perdió.
- **No se reordena.** Dentro de una respuesta todos los eventos llevan el
  mismo `emitido_en` (el reloj del portal al emitirla) y ya vienen por fecha
  del mensaje: se procesan en el orden en que llegan. `emitido_en` solo decide
  si un bloque de estado es más nuevo que el guardado.
- ⚠ Eso supone que **el bloque de estado de `/desde` es el estado ACTUAL** de
  la conversación y no el que tenía cuando se escribió cada mensaje: si fuera
  el antiguo, al llevar un `emitido_en` reciente pisaría un relevo más nuevo.
  Carlos tiene que confirmarlo.
- Los adjuntos llegan como `{nombre: null, mime: "image", url: null}`: se
  tratan igual que los del webhook.
- **Un cron cada 5 minutos** recorre las pasarelas `alma` integradas y pide
  desde cinco minutos antes del último evento procesado: el portal no reintenta
  el reenvío, así que lo que no llegó por el webhook se recoge aquí. Timeout de
  10 s por petición, sin reintentos, y una pasarela que falla se registra y no
  para a las demás. El botón «Recuperar del portal» de la ficha sigue.

### Lo que falta

**Del lado del portal (Carlos, 21-11-2026): todavía no existen `/relevo` ni el
reenvío firmado.** `/enviar` y `/desde` sí. Hasta que exista el reenvío, la
entrada se prueba con `tools/simular_portal.py`; hasta que exista `/relevo`,
los botones de la cola darán error (a la vista, y sin cambiar nada).

- **Nada de 0.3.0 se ha probado en un Odoo**: ni instalado, ni la pantalla, ni
  el cron. Ver «Sin probar» abajo.
- Confirmado por Carlos el 21-11-2026: `/relevo` devuelve SIEMPRE el estado
  resultante (también con error, y Odoo lo copia), la clave de idempotencia,
  `mensaje.cuando` y que el estado de `/desde` es el actual. «Resuelta» con el
  último mensaje del cliente se AVISA, no se impide (los dos lados igual).
  Operador no dado de alta: 409 `operador_no_es_miembro`, el correo solo en
  `detalle`, y el relevo SE HACE (humano, sin asignar) con su estado.
- Aviso que se ve y suena: la pestaña parpadeando hasta que alguien la coge y
  el sonido **solo cuando el contador sube**. Es JavaScript y va con cuidado
  (un fallo en la barra superior deja el backend en blanco).
- Si la IA promete avisar a alguien, escalar: es regla del portal, pero Odoo
  podría detectar la frase y avisar.
- Enviar adjuntos y plantillas.
- Que el webhook y el cron de `/desde` procesen a la vez el mismo mensaje
  podría duplicarlo (los dos miran «¿existe ya?» antes de que el otro guarde).
  Es una ventana de milisegundos; si se ve, un índice único sobre
  `alma_mensaje_id` por canal lo cierra.

### Sin probar (no hay Odoo en la máquina donde se escribe)

- La instalación entera de 0.3.0 (pasan los comprobadores, que no son
  instalar).
- El kanban: el clic en la tarjeta que abre Discuss, los botones con
  `invisible`, el orden de las columnas con `group_expand`.
- El contador del menú (`load_web_menus`) y que el navegador lo refresque.
- La pantalla de Ajustes.
- El cron de avisos con `_trigger`, y la actividad en la ficha del contacto.
- El cron de `/desde` contra el portal de verdad.
- **Sacar la descarga de adjuntos del webhook** antes de que el portal guarde
  ficheros: el portal corta el reenvío a los 3,5 s (Carlos, 21-11-2026) y la
  descarga va hoy dentro. No se pierde nada (lo recoge `/desde`), pero se pierde
  la inmediatez.

## «Ya he recargado, comprobar» (19.0.0.24.0 y 24.1)

La banda roja de cuenta cortada solo se quitaba cuando llegaba el `estado` de
una conversación o al intentar enviar: tras recargar, si nadie escribía, no se
iba nunca (GTS Racing, 10-12-2026). Ahora se pregunta al servidor de ChatRoom
con `GET /api/odoo/cuenta` (Carlos):

- cada 5 minutos, con el cron «ChatRoom: comprobar el saldo de las cuentas».
  Es la autoridad: un periodo de prueba que caduca o un periodo que se cierra
  no mandan ningún evento;
- con el botón **«Ya he recargado, comprobar»** de la banda, como el de la
  licencia de Odoo.

La banda enseña además el **código de recarga** de la cuenta y el saldo
desglosado (disponible = plan + bono − consumido). Si el portal no sabe los
saldos (vienen `null`), no se pintan: nunca un cero inventado.

En 19.0.0.24.1, también en Ajustes › ChatRoom › **Saldo y recargas**: el
estado de la cuenta, el saldo, el código de recarga para copiar y el botón.

## Pantalla «Saldo» (19.0.0.25.0)

David, 10-12-2026: el saldo «ahí encima», sin entrar en Ajustes. Menú
**Saldo · 1.234** en la barra del ChatRoom (el número es el de la última
comprobación; el menú nunca llama al portal). Dentro: el saldo desglosado, el
código de recarga, **Recargar** (copia el código y abre la tienda) y el
consumo por día (30 días) y por mes (12 meses) en barras, de
`GET /api/odoo/consumo` (Carlos). Mientras el portal no lo tenga, la pantalla
lo dice y lo demás funciona. La tienda sale de `url_recarga` en /cuenta o, si
no, de Ajustes › ChatRoom › Tienda para recargar.

No va en la barra de arriba de Odoo (systray) a propósito: un fallo ahí deja el
backend entero en blanco, y ya pasó.

En 19.0.0.25.1, el consumo desglosado si el portal lo manda en `/consumo`:
por tipo (IA, personas, plantillas, llamadas con IA) en barras apiladas y en
porcentaje, por canal, y el coste en € del periodo. Las claves que no lleguen
no se pintan.

## 19.0.0.25.3: el cuadro de escribir volvía como «$0»

En 19.0.0.23.0 el `$0` del replace del Composer quedó con saltos de línea y
otro elemento al lado. Odoo lo busca con `.//*[text()='$0']`: así no lo
encuentra, pinta «$0» literal y el cuadro de escribir desaparece de TODAS las
conversaciones. Va solo en su elemento (`<t>$0</t>`) y `tools/comprobar.sh`
lo comprueba («$0 en las plantillas»). Además, «La atiende» enseña el nombre
del usuario y no su correo, y si el portal manda algo que no es un correo
(un id, con el saludo automático del móvil) dice «otra persona».

## 19.0.0.25.4: sin `asignado_a`, el dueño se conserva

Contrato de Carlos del 10-12-2026: `asignado_a` con correo = la lleva esa
persona; `null` = no la lleva nadie; sin la clave = el portal no ha podido
resolverlo y Odoo conserva lo que tenía. Un `null` por error del portal le
quitó a David una conversación viva y la mandó a «sin atender». Si la
conversación deja de estar en manos de una persona (IA, resuelta), el dueño
se borra aunque no venga la clave.

## 19.0.0.25.5: «Reconectar» rompía el webhook

`mail.gateway` llevaba `mail.activity.mixin` sin `mail.thread`. Al crear la
actividad «Reconectar X» con responsable, `mail.activity` llama a
`message_subscribe` del registro (y al cerrarla `action_feedback` publica en
él): AttributeError dentro del webhook la primera vez que el portal mandara
`reconectar: true`. Ahora hereda también `mail.thread`. Lo vio el port a la 18.

## 19.0.0.26.0: «Saldo: 124.833 CR» en la barra

David, 11-12-2026: con el número solo no se sabía si era dinero. La barra dice
«Saldo: 124.833 CR», en negrita, verde con saldo y rojo a cero o con la cuenta
cortada. Al pulsarlo, la pantalla de Saldo explica arriba que CR son créditos y
no euros. Sin JS en la barra: el rojo sale de cambiar el `xmlid` del menú solo
en lo que devuelve `load_web_menus` (`…menu_chatroom_saldo_agotado`, que no
existe como registro) y de `saldo.css`. Si el portal no sabe el saldo, el menú
dice solo «Saldo», sin color de alarma.

## 19.0.0.26.1: «Para mí» pasa a «Mis chats»

David, 11-12-2026: como operador, lo suyo son «mis chats». Solo cambia el
rótulo del apartado del lateral (y el de su bandeja archivada); la clave
`gts_mias` y la regla son las mismas.

## 19.0.0.26.2: la aplicación se llama «Alma ChatRoom»

David, 11-12-2026: hay otro «ChatRoom» de otro partner de Odoo; con «Alma»
delante no se confunden y el nombre queda nuestro al buscarlo. Cambia el
nombre del módulo (Aplicaciones), el del menú raíz (icono y barra) y el aviso
de la versión. El nombre del menú es traducible: `ir.ui.menu._gts_nombre_de_la_app`
lo escribe en todos los idiomas desde `data/rotulos_data.xml`, en cada
actualización. El apartado «ChatRoom» del lateral de Conversaciones (canales
que no son del portal) no cambia.

## 19.0.0.28.0: comunicados programados y que se repiten

David, 11-12-2026. Cuatro cosas, todas sobre los comunicados de siempre:

- **Programar.** En un comunicado en borrador, «Se envía el» (día y hora, en
  la hora del usuario) y **Programar**. Se comprueba todo en ese momento,
  como al enviar. Sale solo a su hora: el cron «ChatRoom: mandar los
  comunicados programados» (cada 5 minutos, y despertado a la hora justa con
  `_trigger`) lo pasa por el MISMO camino que el botón: `_lanzar_envio` lo
  deja en «Enviando», commit, y el POST sale en el `postcommit` (ver «El
  bucle de eco»). Un commit por comunicado. Hasta su hora se puede cambiar
  todo; «Enviar ahora» y «Quitar de la programación».
  - **No sale con retraso**: si el cron lo ve más de 2 horas tarde (Odoo
    parado), se queda en «No salió» y se avisa a quien lo programó. Un «las
    plazas del martes están reservadas» el miércoles hace más daño.
  - Si a su hora algo no cuadra (plantilla retirada, nadie con teléfono), lo
    mismo: «No salió» con el motivo y aviso en el historial.
  - **En una base neutralizada (`database.is_neutralized`) no manda nada**:
    una staging copiada de producción comparte la clave del portal.
- **Que se repiten** (Comunicados › Que se repiten): plantilla, datos,
  listas, días de la semana, hora, zona horaria (la del usuario; si no,
  Madrid), desde/hasta. **Activar**, **Pausar**, **Reanudar**.
- **Tocar una sola semana.** Cada envío se crea por adelantado como un
  comunicado normal «Programado» (los próximos N, 4 por defecto). Meta no
  deja cambiar el texto fijo de una plantilla aprobada; solo los datos
  {{n}}. Por eso lo de esa semana («¡y feliz Navidad!») se escribe en los
  datos de ESE envío: queda «Cambiado a mano» y la serie ya no lo rehace ni
  lo pisa. Los envíos sin tocar se rehacen al cambiar la serie. «Quitar de
  la programación» salta una semana (el día queda cubierto: no se recrea).
  Un envío por día y serie (índice único). En pausa, los sin tocar se
  borran y los tocados esperan.
- **Fechas en los datos.** «Cómo se pone» tiene dos formatos nuevos para un
  campo de fecha: «Día y hora» (`sábado 13/12 a las 10:00`) y «Solo el día»
  (`sábado 13/12`), en la zona del usuario (si no, la de la empresa; si no,
  Madrid) y siempre en español (`models/fechas.py`). «Tal cual» no cambia:
  un Datetime sigue saliendo en UTC crudo.

Sin probar en un Odoo (no hay en la máquina donde se escribe): la
instalación, las pantallas, el cron y `tests/test_programados.py`.
