# codeswitcher-personas

Pipeline que construye personas ponderadas del focus group de auto insurance a
partir de data demografica medible. Lee `README.md` antes de tocar nada: explica
las fuentes, el estado de cada conector y los dos supuestos del modelo.

## La regla que manda sobre todo

Este proyecto nacio porque los perfiles anteriores los invento un modelo a partir
de reviews sueltas, y por eso no se podian calibrar. Todo lo demas se deriva de
no repetir ese error.

**Una cita se asigna a un segmento solo por autodeclaracion explicita** del tipo
`I'm 34`, `28F`, `my wife and I`, `I live alone`. Nunca por inferencia de estilo
de escritura, que es adivinar con cara de dato. Lo que no trae senal se queda sin
asignar y sirve como lenguaje general del nicho. Ver `extract_signals` en
`src/pipeline/sources/reddit.py`.

**El generador deja la capa cualitativa explicitamente vacia.** Los prompts salen
con la demografia llena y los dolores, objeciones y lenguaje marcados como huecos
a llenar con material real. No los rellenes con biografia inventada: un hueco
visible es honesto, una biografia inventada se lee como dato y contamina la
calibracion.

**Nada de inferir sexo desde "my wife" o "my husband".** Es inferencia disfrazada
de dato y ademas asume que la pareja es heterosexual. Esas frases solo cuentan
como senal de tamano de hogar.

## Las tres capas de un perfil

Un perfil util necesita tres capas, y conviene saber en cual estas trabajando:

1. **Quien es** — edad, sexo, tamano de hogar. Medido con microdatos PUMS.
2. **En que situacion esta** — cuantos vehiculos, que ingreso, cuanto maneja, si
   hay menores en casa. Se mide en la misma fuente: `VARS_SITUACION` en
   `census_pums.py`. Sale como `situacion-por-segmento.csv`. Los centinelas se
   tratan como categoria y no como nulo: `JWMNP = 0` significa que no hay viaje
   al trabajo, que es justo la senal de kilometraje bajo, y borrarla como dato
   faltante seria perder el dato. `HUPAC` mide hijos de 6 a 17, no de 16 a 17,
   asi que como proxy de conductor adolescente sobreestima: es proxy, no
   medicion.
3. **Que le duele** — miedos, objeciones, lenguaje. Solo sale de material textual
   de gente real.

La demografia no genera necesidades de seguro, las genera la situacion. Saltar de
la capa 1 a la capa 3 obliga a adivinar; la capa 2 es el puente. Cuando haya que
emparejar un dolor con un perfil, hazlo por **precondicion situacional** (que
tiene que ser cierto de la vida de alguien para que esa frase le duela) y deja el
enlace escrito, no por parecido de identidad.

## Correr

```bash
uv venv --python 3.12 && uv pip install -e .
personas fetch --geo us:1        # o --geo state:12
personas build --slots 13
personas corpus                  # corpus de Reddit; --reuse reprocesa el crudo
```

Los secretos van en `~/.config/codeswitcher-personas/.env`, nunca en el repo ni
en el vault. Census necesita key gratuita, Reddit necesita una app tipo "script".

## Convenciones

- Documentacion, comentarios y mensajes de commit en espanol, sin acentos ni enes.
- Los docstrings de los conectores explican **por que** se tomo cada decision, no
  solo que hace el codigo. Mantener ese tono al agregar fuentes.
- Los entregables salen hacia el vault; el codigo nunca vive ahi porque sincroniza
  a Drive y un venv regenerandose dentro de una carpeta sincronizada da problemas.
  **No hardcodees la ruta del vault en el repo**, ya se limpio una vez.
- `data/raw/`, `data/parquet/` y `data/*.duckdb` estan en el gitignore. El material
  de investigacion crudo va en `data/raw/` y no se sube.
- **Este repo es PUBLICO en GitHub.** Lo unico que se commitea como salida son
  ejemplos marcados `(SIMULADO)`, como `docs/ejemplo-salida.md`. Los numeros
  reales de campana, los perfiles del cliente y el material de investigacion no
  entran aqui aunque `docs/` este versionado: van al vault. Antes de commitear
  algo en `docs/`, pregunta si puede ser publico.

## Estado de las fuentes

Census PUMS, ACS y FHWA funcionan. **Meta y GA4 estan escritos contra la
referencia oficial pero sin probar**, porque no hay credenciales: verifica el
mapeo de buckets etarios de Meta contra la primera respuesta real antes de
confiar en los numeros.

Fuera de alcance a proposito: la Ad Library de Meta no sirve por API para
anuncios comerciales de US. No construyas pipeline para eso.

## Terminos de uso

El tier gratuito de la Data API de Reddit cubre uso no comercial. Esto es
investigacion para campanas pagas, o sea comercial, y eso requiere acuerdo con
Reddit. Revisalo antes de escalar volumen o publicar el corpus.
