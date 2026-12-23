# Vigilancia normativa de transporte por carretera

Agente que vigila BOE, DOUE, BOCYL, DGT, Ministerio de Transportes y Comisión Europea,
analiza con IA lo publicado, lo compara con la normativa anterior y envía un informe diario por correo.
Incluye una web con histórico y consulta al agente.

Ámbito autonómico: **solo Castilla y León**.
Coste: **0 €** (GitHub público + Firebase Spark + Gemini gratuito + Gmail).

## Estado por fases

- [x] Fase 0: esqueleto del proyecto y configuración
- [~] Fase 1 (pendiente de primera ejecución real): conector BOE + filtro + clasificación jurídica + informe por correo
- [~] Fase 2 (pendiente de publicar): Firestore + web (Novedades, Análisis básico e Histórico)
- [~] Fase 3 (pendiente de primera ejecución real): comparador con el texto consolidado del BOE
- [~] Fase 4a (pendiente de primera ejecución real): BOCYL y DOUE
- [ ] Fase 4b: DGT, Ministerio de Transportes, Comisión Europea
- [ ] Fase 5: chat "Consultar al agente"
- [ ] Fase 6: pruebas y ajuste fino
- [ ] Extras: alertas Telegram, calendario de entradas en vigor, resúmenes semanal/mensual

## Qué debes hacer tú en la Fase 0 (una sola vez)

### 1. Repositorio en GitHub
1. Crea un repositorio **público** (por ejemplo `vigilancia-transporte`).
2. Sube estos archivos tal cual.
3. En *Settings > Pages* activaremos la web más adelante (Fase 2).

> Al ser público, **nunca** escribas claves ni contraseñas en el código. Irán en *Secrets*.
> Tampoco subas informes ni datos: se guardan en Firestore, no en el repositorio.

### 2. Proyecto de Firebase (plan Spark, gratuito)
1. En https://console.firebase.google.com abre tu proyecto.
2. Activa **Firestore Database** (modo producción).
3. Activa **Authentication** con el proveedor **Google**.
4. *Configuración del proyecto > Cuentas de servicio > Generar nueva clave privada*.
   Se descarga un JSON: **no lo subas al repositorio**. Lo guardaremos como secreto.
5. Apunta el **ID del proyecto**.

### 3. Clave de IA gratuita (Gemini)
1. Entra en https://aistudio.google.com con tu cuenta de Google.
2. Crea una clave de API (*Get API key*).

### 4. Correo (Gmail)
1. Activa la verificación en dos pasos en tu cuenta de Google.
2. Crea una **contraseña de aplicación** (16 caracteres) para este proyecto.

### 5. Secretos en GitHub
En *Settings > Secrets and variables > Actions > New repository secret* crea:

| Nombre | Contenido |
|---|---|
| `GEMINI_API_KEY` | Clave de Google AI Studio |
| `FIREBASE_SERVICE_ACCOUNT` | Contenido completo del JSON de la cuenta de servicio |
| `FIREBASE_PROJECT_ID` | ID del proyecto Firebase |
| `GMAIL_USER` | Tu dirección de Gmail |
| `GMAIL_APP_PASSWORD` | La contraseña de aplicación |
| `REPORT_TO` | Correo donde quieres recibir el informe |

## Estructura prevista

```
config.yaml            Materias, normas ancla, tipos jurídicos y modelo de IA (editable)
requirements.txt       Dependencias de Python
vigilancia.py          Agente (BOE, análisis con IA, correo, Firestore)
fuentes.py             Conectores BOCYL (CSV) y DOUE (SPARQL)
comparador.py          Comparación con la redacción anterior (BOE consolidado)
.github/workflows/vigilancia.yml   Ejecución diaria y manual (se sube a esa carpeta)
docs/index.html, docs/config.js   Página web (GitHub Pages sirve desde /docs)
firestore.rules        Reglas de seguridad (se pegan en la consola de Firebase)
```

## Aviso

Los análisis generados por IA son una ayuda de vigilancia, no asesoramiento jurídico.
Cada punto del informe enlaza a la publicación oficial, que es la única fuente con valor jurídico.
