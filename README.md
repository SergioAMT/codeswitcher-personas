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
| Census ACS 5-year (B25045, B08014, B08201) | funcionando | gratis | key gratuita |
| FHWA DL-22 licencias por edad y sexo | funcionando | gratis | ninguna |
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

**2. Independencia (por ahora).** ACS publica marginales, no la distribucion
conjunta. Con solo marginales y semilla uniforme, el IPF converge exactamente al
producto exterior, o sea a independencia entre edad, sexo y tamano de hogar. Eso
es falso en la realidad (los hogares grandes sesgan joven). El codigo lo declara
en cada corrida en vez de esconderlo.

Se arregla solo cuando entre Meta: su breakdown `age,gender` da el cruce
*observado*, que entra como semilla del IPF y lo rastrilla contra los marginales
de Census. Ahi deja de ser independencia y pasa a ser estimacion real. **Esa es
la razon principal para conseguir el acceso a la cuenta publicitaria.**

## Por que la segmentacion default es `age,sex` y no las tres

Con 3x2x4 = 24 segmentos y 13 slots, toda celda queda con cuota menor a 1.3 y el
reparto degenera en "un slot a cada uno de los 13 mayores", que no pondera nada.
Con `age,sex` son 6 segmentos y el reparto sale 4/3/2/2/1/1, que si refleja la
audiencia. El tamano de hogar se reporta como valor modal del segmento.

El CLI avisa si eliges dimensiones que van a degenerar el reparto.

## Lo que el generador se niega a hacer

Los prompts traen la capa demografica llena y la capa cualitativa (dolores,
objeciones, lenguaje) **explicitamente vacia**, marcada para llenar con citas
reales. Un hueco visible es honesto; una biografia inventada se lee como dato y
contamina la calibracion, que es exactamente como llegamos al problema actual.
