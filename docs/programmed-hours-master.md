# Horarios y total maestro — agosto–diciembre 2026

El reporte ejecutivo por campus usa exclusivamente la suma de **H / Hrs Total** de CargaHorariosMAestro.xlsx. Las filas repetidas se suman por identidad interna confirmada; el identificador del Excel no es la clave interna. El valor es global por persona, sin reparto por campus. Cero es válido. No se cambian contratos ni se recalcula este total por festivos, exenciones o excepciones.

Una referencia debe ser única y cubrir toda la semana. En otro caso se muestra «Horas programadas pendientes», se omiten sus diferencias y el total general se marca incompleto. Las exclusiones por baja y contrato incompleto se conservan. Horas semanales y conciliación siguen calculándose con horarios. Las horas trabajadas/acreditadas mantienen sus reglas actuales.

## Revisión antes de aplicar

Desde backend, con STARTUP_BOOTSTRAP_ENABLED=false y PYTHONPATH=.:

```bash
.venv/bin/python -m app.services.revised_schedule_import ../Horarios.xlsx --output ../reportes/actualizacion_20261127/horarios
.venv/bin/python -m app.services.programmed_hours_import ../CargaHorariosMAestro.xlsx --output ../reportes/actualizacion_20261127/totales
```

Ambos comandos hacen solo lectura y generan JSON y XLSX privados. No deben regenerarse las revisiones aprobadas sin revisarlas nuevamente. No crear identidades automáticamente. «SIN MAESTRO» se ignora; solapamientos bloquean la semana de esa persona, no su total independiente si está identificado.

La revisión conjunta se entrega en reportes/actualizacion_20261127/Revision_conjunta.xlsx. La aprobación debe distinguir IDs de horarios y de totales. Los JSON de IDs aprobados son listas de enteros internos. Las revisiones contienen hashes del archivo y estado de datos; cualquier cambio concurrente obliga a revisar de nuevo.

## Migración y despliegue

```bash
sudo bash infra/scripts/redeploy_programadas_maestro.sh --check
sudo bash infra/scripts/redeploy_programadas_maestro.sh --migrate
sudo bash infra/scripts/redeploy_programadas_maestro.sh --deploy
```

0017 es aditiva y solo crea programmed_hours_imports/programmed_hours. --migrate respalda PostgreSQL y aplica exclusivamente hasta 0017; no importa datos. --deploy exige 0017, copia la versión activa a un directorio aislado, aplica archivos con hashes, compila, prueba y publica solo los dos servicios. La base activa esperada es 20261125T154854Z-referencia-contractual. Detiene la publicación si cambió. Mantiene Python y dependencias de producción, Nginx, firewall y otros proyectos. Genera rollback.sh en el respaldo; conserva tablas/datos al revertir el código.

Hasta aplicar totales, el nuevo reporte mostrará horas programadas pendientes. Coordinar la importación aprobada antes de activar el frontend para evitar ese intervalo.

## Aplicación (solo después de aprobación de la revisión)

```bash
# Desde backend. Reemplazar rutas de los JSON de IDs por los realmente aprobados.
STARTUP_BOOTSTRAP_ENABLED=false PYTHONPATH=. .venv/bin/python -m app.services.revised_schedule_import ../Horarios.xlsx --output ../reportes/aplicacion_horarios --apply-review ../reportes/actualizacion_20261127/horarios/revision.json --approved-ids /ruta/ids_horarios_aprobados.json --authorization 'Autorización explícita del responsable'
STARTUP_BOOTSTRAP_ENABLED=false PYTHONPATH=. .venv/bin/python -m app.services.programmed_hours_import ../CargaHorariosMAestro.xlsx --output ../reportes/aplicacion_totales --apply-review ../reportes/actualizacion_20261127/totales/review.json --approved-ids /ruta/ids_totales_aprobados.json --author 'Responsable y referencia de autorización'
```

Cada comando crea y verifica un pg_dump antes de escribir, bloquea concurrentes y aplica en una transacción. Son operaciones independientes: aprobar los horarios no aprueba automáticamente totales ni viceversa. No aplicar todos los candidatos sin confirmación. El importador guarda versiones anteriores, sumandos y autor. Un request idéntico es idempotente. La función rollback(db, operation_id) restaura únicamente si no hubo modificaciones posteriores; la reversión operativa requiere respaldo y transacción explícitos. El importador de horarios conserva su CLI de reversión auditada.

## Validación

Pruebas de parser, sumas, cero, identidades, concurrencia, auditoría, reversión, vigencias, totales pendientes, autenticación y regresiones de contratos/horarios. No se fabrican sesiones: la comprobación visual autenticada en producción queda a cargo del usuario autorizado tras publicar.
