# codeswitcher-personas

Pipeline para construir **personas ponderadas** del focus group del nicho auto
insurance, a partir de data demografica medible en vez de perfiles inventados.

Nace del problema concreto: los perfiles actuales del focus group los invento un
modelo a partir de reviews de Reddit y Trustpilot, y por eso no se pueden
calibrar. Ademas no estan balanceados: si el 60% de la audiencia son mujeres, el
60% de los slots deberia serlo.

## Que produce

Dos archivos en `Sergio Vault/Codeswitcher/focus-group-personas/`:

- `tabla-ponderacion.csv` — segmento, % de audiencia y cuantos de los 13 slots
- `personas-ponderadas.md` — la tabla mas los prompts listos para pegar

Ejemplo de salida con datos simulados: [docs/ejemplo-salida.md](docs/ejemplo-salida.md)

## Por que el codigo no vive en el vault

El vault sincroniza a Google Drive. Un venv y archivos parquet regenerandose
dentro de una carpeta sincronizada es pedir problemas. Aqui solo salen los
entregables finales hacia el vault. **Los secretos tampoco van ahi**: van en
`~/.config/codeswitcher-personas/.env`.

## Instalacion

```bash
cd ~/Projects/codeswitcher-personas
uv venv --python 3.12
uv pip install -e .
```

## Lo unico que falta para correr con datos reales

La API de Census **ya no acepta consultas anonimas**. Necesitas una key, que es
gratis y llega por correo en segundos:

https://api.census.gov/data/key_signup.html

```bash
mkdir -p ~/.config/codeswitcher-personas
cp .env.example ~/.config/codeswitcher-personas/.env
# pega la key en CENSUS_API_KEY
```

## Uso

```bash
personas fetch --geo us:1          # nacional
personas fetch --geo state:12      # solo Florida
personas build --slots 13
```

Ya hay un crudo **simulado** cargado, marcado como `(SIMULADO)`, para que
`build` corra sin key y veas la forma del entregable. Bajalo con `fetch` en
cuanto tengas la key y queda reemplazado por data real.

## Fuentes

| Fuente | Estado | Costo | Dependencia |
|---|---|---|---|
| Census PUMS (microdatos, cruce real) | funcionando | gratis | key gratuita |
| Census ACS 5-year (B25045, B08014, B08201) | funcionando | gratis | key gratuita |
| FHWA DL-22 licencias por edad y sexo | funcionando | gratis | ninguna |
| Reddit Data API | escrito, extraccion probada | gratis | app tipo "script" |
| Meta Marketing API Insights | escrito, sin probar | gratis | acceso `ads_read` a la cuenta |
| GA4 Data API | escrito, sin probar | gratis | Google Signals activo |

Meta y GA4 estan escritos contra la referencia oficial pero **no probados**,
porque no hay credenciales todavia. Verifica el mapeo de buckets etarios de Meta
contra la primera respuesta real antes de confiar en los numeros.

Fuera de alcance a proposito: la Ad Library de Meta **no sirve por API** para
anuncios comerciales de US. `ad_type=ALL` solo devuelve resultados cuando
`ad_reached_countries` apunta a la UE o UK, por la DSA. Para competencia US toca
la UI a mano o un proveedor pago. No construyas pipeline para eso.

## Los dos supuestos que tienes que entender

**1. Universos mezclados.** B25045 y B08201 cuentan hogares; B08014 cuenta
trabajadores de 16+. No son comparables en crudo. Por eso cada marginal se
convierte a proporcion antes de combinarse: estamos combinando *distribuciones*,
no conteos.

**2. Independencia: RESUELTO con PUMS.** Las tablas agregadas publican
marginales, no el conjunto. Con solo marginales habria que asumir independencia
entre edad, sexo y tamano de hogar, cosa falsa.

PUMS lo resuelve de raiz: son microdatos, un registro por persona, asi que el
cruce se tabula directamente. Medido sobre los 25 estados, el supuesto de
independencia erraba hasta **3.2 pp** y cambiaba el hogar tipico de 2 de los 6
segmentos: el hombre de 35-64 vive en hogar de 4+ y no de 2, y la mujer de 65+
vive **sola** y no en pareja. Esa ultima es una persona distinta.

De paso arregla el punto 1: en PUMS las tres dimensiones salen del mismo
universo (jefes de hogar con vehiculo). Por eso el marginal de sexo cambia de
52.9/47.1 a 49.6/50.4 — B08014 medía sexo de TRABAJADORES, que sesga masculino.

Validacion cruzada: PUMS y las tablas agregadas dan 46.26M y 46.24M hogares
(0.04% de diferencia) y coinciden en edad y hogar casi al decimal. Dos caminos
de calculo independientes que concuerdan.

Queda pendiente **quien reacciona a los anuncios**, que solo lo sabe Meta.

## Por que la segmentacion default es `age,sex` y no las tres

Con 3x2x4 = 24 segmentos y 13 slots, toda celda queda con cuota menor a 1.3 y el
reparto degenera en "un slot a cada uno de los 13 mayores", que no pondera nada.
Con `age,sex` son 6 segmentos y el reparto sale 4/3/2/2/1/1, que si refleja la
audiencia. El tamano de hogar se reporta como valor modal del segmento.

El CLI avisa si eliges dimensiones que van a degenerar el reparto.

## Corpus de Reddit (capa cualitativa)

```bash
personas corpus              # baja y procesa
personas corpus --reuse      # reprocesa el ultimo crudo sin volver a bajar
```

Reddit **bloquea todo sin autenticar** (403 tanto en `.json` como en `oauth`).
Necesitas una app tipo "script", gratis, en https://www.reddit.com/prefs/apps
Se usa `grant_type=client_credentials`: token de solo lectura, sin tu contrasena.

Produce `corpus-reddit.csv` y `citas-por-segmento.md` en el vault.

**Como se asigna una cita a un segmento.** Solo por autodeclaracion explicita:
`I'm 34`, `28F`, `my wife and I`, `I live alone`. Nunca por inferencia de estilo
de escritura, que es adivinar con cara de dato. Lo que no trae senal queda sin
asignar y sigue sirviendo como lenguaje general del nicho.

Dos decisiones deliberadas en la extraccion:

- El token edad+sexo exige ir **pegado** (`28F`, no `25 f`). Con espacio se colaba
  cualquier cosa: "deductible is 25 f", "car has 50 m miles". Hay ademas un
  lookbehind de `$` para no capturar montos como `$25M`.
- **No** se infiere sexo desde "my wife" / "my husband". Eso es inferencia
  disfrazada de dato y asume que la pareja es heterosexual. Esas frases solo
  cuentan como senal de tamano de hogar.

**Terminos de uso.** El tier gratuito de la Data API de Reddit cubre uso no
comercial. Esto es investigacion para campanas pagas, o sea comercial, y eso
requiere acuerdo con Reddit. Revisalo antes de escalar volumen o publicar el
corpus. Para uso interno y exploratorio el volumen es minimo y va con rate limit.

## Lo que el generador se niega a hacer

Los prompts traen la capa demografica llena y la capa cualitativa (dolores,
objeciones, lenguaje) **explicitamente vacia**, marcada para llenar con citas
reales. Un hueco visible es honesto; una biografia inventada se lee como dato y
contamina la calibracion, que es exactamente como llegamos al problema actual.
