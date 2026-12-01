# Corrección de sedes de departamentos — 1 diciembre 2026

CME-Imagen y otros seis departamentos tenían campus nulo. El selector utilizaba ese dato del catálogo; los reportes por campus filtraban esos departamentos fuera de la sede. La normalización no reconocía los prefijos cortos y la sincronización no completaba los departamentos existentes.

Se completaron únicamente las sedes de los IDs 58 (Montejo), 62 y 72 (Mérida), 69 y 95 (Valladolid), 92 y 93 (Chetumal). BAJAS NOMINA, ID 94, se conserva sin sede. No se modificaron fichas de colaboradores, asignaciones, permisos, contratos, horarios ni checadas.

El recibo privado y el respaldo están en `reportes/reparacion_sedes_20261201/`. La reparación es independiente del redeploy y **no se repite al desplegar**.

## Comprobación y reversión de datos

Desde `backend`, usando las credenciales configuradas de esta aplicación:

```bash
STARTUP_BOOTSTRAP_ENABLED=false PYTHONPATH=. .venv/bin/python -m app.services.repair_department_campuses check --output ../reportes/reparacion_sedes_20261201
```

Una lista vacía indica que los siete departamentos ya están corregidos. El modo `apply` crea un respaldo PostgreSQL verificado y audita los valores anteriores/nuevos; rechaza nombres, sedes o estados inesperados. No volver a ejecutar sin revisar el recibo existente.

Reversión explícita, solo si se solicita:

```bash
STARTUP_BOOTSTRAP_ENABLED=false PYTHONPATH=. .venv/bin/python -m app.services.repair_department_campuses rollback --output ../reportes/reparacion_sedes_20261201 --receipt ../reportes/reparacion_sedes_20261201/repair.json
```

La reversión crea otro respaldo y se bloquea si cualquiera de los departamentos fue modificado posteriormente. Un recibo con estado `prepared` requiere comprobar el resultado de la transacción antes de intentar otra acción.

## Prevención y frontend

La normalización reconoce MTJ, CME, CVA y CCH con separadores y sin distinguir mayúsculas. Las importaciones y la sincronización completan sedes vacías; las sedes contradictorias no se sobrescriben y generan una advertencia de revisión en los registros.

El selector muestra `Sin sede · Nombre` cuando falte el dato. El ejecutivo no consulta Valladolid por defecto si se proporcionó un departamento sin sede; muestra una explicación. Solo la entrada directa al reporte por campus conserva el valor predeterminado.

## Redeploy

```bash
sudo bash /home/gaibarra/modeloasist/infra/scripts/redeploy_sedes_departamentos.sh --check
sudo bash /home/gaibarra/modeloasist/infra/scripts/redeploy_sedes_departamentos.sh --deploy
```

Base verificada: `20261201T161118Z-ejecutivo-departamento`. El script añade once archivos específicos a una copia aislada, comprueba hashes, ejecuta pruebas, lint, TypeScript y build; prueba en puertos temporales, publica backend y frontend y monitorea cinco minutos. Conserva los ajustes previos y genera reversión del código. No ejecuta migraciones ni reparaciones de datos, ni cambia Nginx u otros servicios. La reversión de código mantiene las sedes corregidas.

Validación autenticada tras publicar: selector de los siete departamentos, contexto activo, reportes por campus/departamento, CSV e impresión. Mantener las reglas de exclusión: corregir una sede no convierte a todos sus colaboradores en elegibles.
